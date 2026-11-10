package collector.parser;

import collector.entity.NewsSource;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.jsoup.Connection;
import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.domain.PageRequest;
import collector.entity.NewsPage;
import collector.repository.NewsPageRepository;
import collector.pipeline.IndexingQueue;
import collector.pipeline.RawPageStorage;

import java.io.IOException;
import java.time.Duration;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Template Method: общий алгоритм, конкретный парсер задаёт правила извлечения. */
public abstract class AbstractNewsParser {
    private static final Logger log = LoggerFactory.getLogger(AbstractNewsParser.class);
    private static final Pattern DATE_PUBLISHED = Pattern.compile("\"datePublished\"\\s*:\\s*\"([^\"]+)\"");
    private static final int IGNORED_LIMIT = 10_000;
    // Свежая короткая статья перечитывается: сайты публикуют заметку в одну-две фразы и дописывают ее позже
    // (URA.RU, РБК с пометкой «Материал дополняется»). Сколько часов после сбора, как часто и сколько раз,
    // сколько статей за обход и на сколько символов текст должен вырасти, чтобы статья обновилась
    public static final int SHORT_TEXT = 600;
    public static final Duration REFRESH_WINDOW = Duration.ofHours(12);
    private static final Duration REFRESH_INTERVAL = Duration.ofMinutes(20);
    private static final int MAX_REFRESHES = 3;
    // короче этого текст из сохраненной копии не берется: значит, на странице его не нашли
    private static final int MIN_SAVED_TEXT = 100;
    private static final int REFRESH_PER_RUN = 5;
    private static final int GROWTH_MIN = 50;
    // хвост анонса в конце текста из ленты: «Читать далее», «Читать полностью»
    private static final Pattern TEASER_TAIL = Pattern.compile("^(читать далее|читать дальше|читать полностью)[.…]*$",
            Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    // Не фото статьи: карточки для соцсетей с заголовком поверх картинки (N1 – html-to-img, Прайм – /sharing/),
    // общая заставка сайта (Банк России – share-1.jpg), логотипы, значки
    private static final Pattern NOT_PHOTO = Pattern.compile(
            "html-to-img|/sharing/|share[-_.]|logo|\\.(svg|gif)(\\?|$)", Pattern.CASE_INSENSITIVE);
    // Заглушка вместо фото у статей без своей картинки: URA.RU подписывает ее «Срочная новость, заглушка, ура ру»
    protected static final Pattern PLACEHOLDER = Pattern.compile("заглушк", Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    protected final ObjectMapper json = new ObjectMapper();
    private final NewsPageRepository pageRepository;
    private final RawPageStorage rawPages;
    private final IndexingQueue indexingQueue;
    // Статьи, которые скачивались, но не сохранены: дубль по заголовку или чужая рубрика. Запоминаются,
    // чтобы не скачивать их на каждом обходе. После перезапуска список пустой, и они проверяются один раз заново.
    private final Set<String> ignored = Collections.synchronizedSet(Collections.newSetFromMap(
            new LinkedHashMap<>() {
                @Override
                protected boolean removeEldestEntry(Map.Entry<String, Boolean> eldest) {
                    return size() > IGNORED_LIMIT;
                }
            }));

    protected AbstractNewsParser(NewsPageRepository pageRepository, RawPageStorage rawPages, IndexingQueue indexingQueue) {
        this.pageRepository = pageRepository;
        this.rawPages = rawPages;
        this.indexingQueue = indexingQueue;
    }

    /** Позволяет добавить другой тип сайта без изменения контроллера. */
    public abstract boolean supports(NewsSource source);

    public final ParseResult parse(NewsSource source, int maxArticles, long delayMs) {
        int found = 0;
        int saved = 0;
        int skipped = 0;
        int filtered = 0;
        int failed = 0;

        try {
            Document listing = loadListing(source.getUrl());
            List<String> articleUrls = extractArticleLinks(listing, source);
            found = articleUrls.size();

            // лимит считает только скачанные статьи: уже известные пропускаются без запроса к сайту,
            // поэтому лента, где за 15 минут вышло больше статей, чем лимит, дочитывается на следующих обходах
            int downloaded = 0;
            for (String articleUrl : articleUrls) {
                if (downloaded >= maxArticles) break;
                try {
                    if (ignored.contains(articleUrl) || pageRepository.existsByUrl(articleUrl)) {
                        skipped++;
                        continue;
                    }

                    downloaded++;
                    Article article = withoutClutter(readArticle(source, listing, articleUrl, delayMs));
                    if (article == null) {
                        ignored.add(articleUrl);
                        filtered++;
                        continue;
                    }
                    if (article.title().isBlank() || article.text().isBlank()) {
                        log.warn("Missing title or content: {}", articleUrl);
                        // верстка не та (например, лонгриды N1): повторное скачивание ничего не изменит
                        ignored.add(articleUrl);
                        failed++;
                        continue;
                    }

                    // в news дата публикации обязательна: если на странице её нет, берём время сбора
                    OffsetDateTime publishedAt = article.publishedAt();
                    if (publishedAt == null) {
                        log.info("No publication date, using collection time: {}", articleUrl);
                        publishedAt = OffsetDateTime.now();
                    }

                    if (pageRepository.existsByTitle(article.title())) {
                        log.debug("Duplicate title, already saved from another source: {}", articleUrl);
                        ignored.add(articleUrl);
                        skipped++;
                        continue;
                    }

                    String rawKey = rawPages.save(source.getId(), articleUrl, article.raw());
                    NewsPage page = pageRepository.save(new NewsPage(article.title(), article.text(), source, articleUrl,
                            publishedAt, rawKey, article.imageUrl(), article.html()));
                    indexingQueue.publish(page.getId());
                    saved++;
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    return new ParseResult(source.getName(), found, saved, skipped, filtered, failed + 1,
                            "Interrupted");
                } catch (IOException | RuntimeException ex) {
                    failed++;
                    log.warn("Failed article {}: {}", articleUrl, ex.toString());
                }
            }
            int refreshed = refreshShort(source, listing, REFRESH_WINDOW, REFRESH_PER_RUN, delayMs);
            return new ParseResult(source.getName(), found, saved, skipped, filtered, failed, refreshed, null);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            return new ParseResult(source.getName(), found, saved, skipped, filtered, failed, "Interrupted");
        } catch (IOException | RuntimeException ex) {
            log.warn("Failed source {}: {}", source.getUrl(), ex.toString());
            return new ParseResult(source.getName(), found, saved, skipped, filtered, failed, ex.getMessage());
        }
    }

    /**
     * Перечитывает свежие короткие статьи источника, собранные не раньше чем window назад: если текст вырос,
     * статья обновляется (текст, разметка, картинка, копия страницы) и снова уходит в ai-worker.
     * Каждая статья перечитывается не чаще раза в REFRESH_INTERVAL и не больше MAX_REFRESHES раз.
     *
     * @return сколько статей обновилось
     */
    public final int refreshShort(NewsSource source, Document listing, Duration window, int limit, long delayMs)
            throws InterruptedException {
        OffsetDateTime now = OffsetDateTime.now();
        int refreshed = 0;
        for (NewsPage page : pageRepository.findToRefresh(source.getId(), now.minus(window), now.minus(REFRESH_INTERVAL),
                MAX_REFRESHES, SHORT_TEXT, PageRequest.of(0, limit))) {
            try {
                Article fresh = withoutClutter(rereadArticle(source, listing, page.getUrl(), delayMs));
                if (fresh == null || fresh.text().length() < page.getContent().length() + GROWTH_MIN) {
                    pageRepository.markRefreshed(page.getId());
                    continue;
                }
                String rawKey = rawPages.save(source.getId(), page.getUrl(), fresh.raw());
                pageRepository.refresh(page.getId(), fresh.text(), fresh.html(), fresh.imageUrl(), rawKey);
                indexingQueue.publish(page.getId());
                refreshed++;
                log.info("Статья {} дописана на сайте: было {} символов, стало {}", page.getId(),
                        page.getContent().length(), fresh.text().length());
            } catch (IOException | RuntimeException ex) {
                pageRepository.markRefreshed(page.getId());
                log.warn("Не удалось перечитать статью {}: {}", page.getUrl(), ex.toString());
            }
        }
        return refreshed;
    }

    /** Лента или страница со списком статей источника: для перечитывания вне обычного обхода. */
    public Document listingOf(NewsSource source) throws IOException {
        return loadListing(source.getUrl());
    }

    /** Статья, собранная раньше, читается заново. По умолчанию так же, как при сборе. */
    protected Article rereadArticle(NewsSource source, Document listing, String url, long delayMs)
            throws IOException, InterruptedException {
        return readArticle(source, listing, url, delayMs);
    }

    /**
     * Текст без хвоста анонса («Читать далее» последним абзацем) и без лишних абзацев по правилам
     * ArticleHtml.withoutClutter: рекламы, «Читайте также», призывов подписаться. Разметку чистит ArticleHtml.
     */
    static Article withoutClutter(Article article) {
        if (article == null) return null;
        List<String> paragraphs = new ArrayList<>(List.of(article.text().split("\n\n")));
        while (!paragraphs.isEmpty() && TEASER_TAIL.matcher(paragraphs.get(paragraphs.size() - 1).trim()).matches()) {
            paragraphs.remove(paragraphs.size() - 1);
        }
        String text = String.join("\n\n", ArticleHtml.withoutClutter(paragraphs)).trim();
        return new Article(article.title(), text, article.publishedAt(), article.raw(), article.imageUrl(),
                article.html());
    }

    protected Connection connect(String url) {
        return Jsoup.connect(url)
                .userAgent("Mozilla/5.0 (compatible; MSMMCollector/0.2; educational project)")
                .timeout(15_000);
    }

    protected Document loadPage(String url) throws IOException {
        return connect(url).get();
    }

    /** Страница со списком статей. Парсер RSS читает ее как XML. */
    protected Document loadListing(String url) throws IOException {
        return loadPage(url);
    }

    /**
     * Статья по адресу из списка. По умолчанию скачивается ее страница. Возвращает null, если статья
     * не из нужных рубрик источника: такие не сохраняются и не считаются ошибкой.
     */
    protected Article readArticle(NewsSource source, Document listing, String url, long delayMs)
            throws IOException, InterruptedException {
        if (delayMs > 0) Thread.sleep(delayMs);
        Document page = loadPage(url);
        return new Article(extractTitle(page), extractText(page), extractPublishedAt(page), page.outerHtml(),
                extractImage(page), htmlOrText(page));
    }

    protected abstract List<String> extractArticleLinks(Document listing, NewsSource source);
    protected abstract String extractTitle(Document article);
    protected abstract String extractText(Document article);

    /**
     * Дата публикации статьи или null, если на странице ее нет. Берется из разметки schema.org (datePublished),
     * запасной вариант: первый тег time с атрибутом datetime.
     */
    protected OffsetDateTime extractPublishedAt(Document article) {
        for (Element script : article.select("script[type=application/ld+json]")) {
            Matcher matcher = DATE_PUBLISHED.matcher(script.data());
            if (matcher.find()) {
                OffsetDateTime date = parseDate(matcher.group(1));
                if (date != null) return date;
            }
        }
        Element time = article.selectFirst("time[datetime]");
        return time == null ? null : parseDate(time.attr("datetime"));
    }

    /**
     * Адрес картинки статьи или null. Сама картинка не скачивается: кабинет загружает ее с сайта источника.
     * Порядок: фото, которое знает конкретный парсер (mainPhoto), картинка статьи в JSON-LD, og:image,
     * twitter:image, link rel=image_src. JSON-LD раньше og:image: в og:image сайты часто кладут карточку
     * для соцсетей с заголовком поверх фото (URA.RU, N1, Прайм). Карточки, заставки и логотипы пропускаются.
     */
    protected String extractImage(Document page) {
        List<String> candidates = new ArrayList<>();
        candidates.add(mainPhoto(page));
        boolean placeholder = false;
        for (JsonNode article : schemaArticles(page)) {
            for (JsonNode image : asList(article.path("image"))) {
                if (PLACEHOLDER.matcher(image.path("description").asText("") + image.path("name").asText("")).find()) {
                    placeholder = true;
                    continue;
                }
                String value = image.isTextual() ? image.asText() : image.path("url").asText(image.path("contentUrl").asText(""));
                // в JSON-LD адрес бывает относительным
                candidates.add(value.isBlank() ? "" : resolve(page, value));
            }
        }
        // Сайт сам пометил картинку статьи как заглушку: своего фото у статьи нет, а в og:image у нее та же
        // заглушка, только карточкой с заголовком и с отдельным адресом у каждой статьи (URA.RU)
        if (!placeholder) {
            candidates.add(page.select("meta[property=og:image]").attr("abs:content"));
            candidates.add(page.select("meta[name=twitter:image]").attr("abs:content"));
            candidates.add(page.select("link[rel=image_src]").attr("abs:href"));
        }
        return candidates.stream().map(AbstractNewsParser::photoOrNull).filter(value -> value != null).findFirst()
                .orElse(null);
    }

    /** Фото статьи, если парсер знает, где оно в верстке сайта. По умолчанию нет. */
    protected String mainPhoto(Document page) {
        return null;
    }

    /** Адрес, если это фото: абсолютный http(s) и не карточка, заставка или логотип. Иначе null. */
    protected static String photoOrNull(String url) {
        if (url == null || url.isBlank()) return null;
        String value = url.trim();
        if (!value.startsWith("http://") && !value.startsWith("https://")) return null;
        return NOT_PHOTO.matcher(value).find() ? null : value;
    }

    private static String resolve(Document page, String value) {
        Element link = page.createElement("a").attr("href", value);
        link.setBaseUri(page.location());
        return link.absUrl("href");
    }

    /** Элемент страницы с телом статьи или null, если парсер его не знает. */
    protected Element articleBody(Document page) {
        return null;
    }

    /**
     * Подготовка копии тела статьи перед очисткой: здесь парсер заменяет то, что сайт дорисовывает в браузере
     * (видео, встроенные посты), понятной вставкой. По умолчанию ничего не меняется.
     */
    protected void prepareBody(Element body, String url) {
    }

    /** Тело статьи с разметкой (ArticleHtml) или null, если его не удалось найти. */
    protected String extractHtml(Document page) {
        Element body = articleBody(page);
        if (body == null) return null;
        Element copy = body.clone();
        prepareBody(copy, page.location());
        return ArticleHtml.clean(copy, page.location());
    }

    /** Тело статьи с разметкой, а если его нет, текст статьи, разбитый на абзацы. */
    protected String htmlOrText(Document page) {
        String html = extractHtml(page);
        return html != null ? html : ArticleHtml.fromText(extractText(page));
    }

    /**
     * Картинка, тело статьи и текст по ее сохраненной копии (news.raw_key): для статей, собранных до того, как
     * collector стал их запоминать или поменял правила разбора. Сайт при этом не запрашивается.
     */
    public Saved fromSaved(String raw, String url) {
        Document page = parseSaved(raw, url);
        return new Saved(extractImage(page), htmlOrText(page), savedText(extractText(page)));
    }

    /** Сохраненная страница статьи. Парсер может сразу убрать с нее лишнее, как при сборе. */
    protected Document parseSaved(String raw, String url) {
        return Jsoup.parse(raw, url);
    }

    /** Текст статьи по нынешним правилам (без лишних абзацев); null, если текста почти нет. */
    static String savedText(String text) {
        String clean = String.join("\n\n", ArticleHtml.withoutClutter(List.of(text.split("\n\n")))).trim();
        return clean.length() < MIN_SAVED_TEXT ? null : clean;
    }

    /**
     * Что берется из сохраненной копии статьи: адрес картинки, тело с разметкой и текст, любое может быть null.
     */
    public record Saved(String imageUrl, String html, String text) {
        public Saved(String imageUrl, String html) {
            this(imageUrl, html, null);
        }
    }

    /** Объекты статьи из JSON-LD (NewsArticle, Article и подобные), в том числе внутри массивов и @graph. */
    protected List<JsonNode> schemaArticles(Document page) {
        List<JsonNode> articles = new ArrayList<>();
        for (Element script : page.select("script[type=application/ld+json]")) {
            try {
                collectArticles(json.readTree(script.data()), articles);
            } catch (JsonProcessingException ignored) {
                // битый JSON-LD не мешает взять данные из микроразметки
            }
        }
        return articles;
    }

    private static void collectArticles(JsonNode node, List<JsonNode> articles) {
        if (node.isArray()) {
            node.forEach(child -> collectArticles(child, articles));
        } else if (node.isObject()) {
            if (node.has("articleBody") || node.path("@type").asText("").endsWith("Article")) articles.add(node);
            collectArticles(node.path("@graph"), articles);
        }
    }

    protected static List<JsonNode> asList(JsonNode node) {
        if (node.isArray()) {
            List<JsonNode> values = new ArrayList<>();
            node.forEach(values::add);
            return values;
        }
        return node.isMissingNode() || node.isNull() ? List.of() : List.of(node);
    }

    protected static OffsetDateTime parseDate(String value) {
        try {
            return OffsetDateTime.parse(value.trim());
        } catch (DateTimeParseException ex) {
            return null;
        }
    }

    /**
     * Статья перед сохранением. raw – то, что уходит копией в S3: страница статьи или элемент ленты.
     * imageUrl – адрес картинки статьи на сайте источника или null, html – тело статьи с разметкой для кабинета.
     */
    public record Article(String title, String text, OffsetDateTime publishedAt, String raw, String imageUrl,
                          String html) { }

    /** filtered: статьи не из нужных рубрик источника, refreshed: дописанные на сайте и обновленные у нас. */
    public record ParseResult(String source, int linksFound, int saved, int alreadyExists, int filtered, int failed,
                              int refreshed, String error) {
        public ParseResult(String source, int linksFound, int saved, int alreadyExists, int filtered, int failed,
                           String error) {
            this(source, linksFound, saved, alreadyExists, filtered, failed, 0, error);
        }
    }
}
