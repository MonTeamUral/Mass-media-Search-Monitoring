package collector.parser;

import collector.entity.NewsSource;
import com.fasterxml.jackson.databind.JsonNode;
import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.jsoup.parser.Parser;
import org.springframework.stereotype.Component;
import collector.repository.NewsPageRepository;
import collector.pipeline.IndexingQueue;
import collector.pipeline.RawPageStorage;

import java.io.IOException;
import java.time.OffsetDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import java.util.stream.Stream;

/**
 * RSS-ленты. Заголовок, ссылка, дата и рубрика берутся из ленты. Полный текст тоже, если он там есть
 * (у РБК поле rbc_news:full-text, у Банка России весь пресс-релиз в description), иначе со страницы статьи
 * из разметки schema.org: так его отдают Прайм и URA.RU.
 * Если у источника заданы рубрики (sources.categories), сохраняются только статьи из них. Когда рубрики
 * нет в самой ленте (URA.RU), она берется со страницы статьи.
 */
@Component
public class RssNewsParser extends AbstractNewsParser {
    // текст длиннее этого и без переводов строк разбивается на абзацы по блокам страницы
    private static final int PARAGRAPHS_FROM = 600;
    // короче этого элемент не считается абзацем: подписи, кнопки, даты
    private static final int BLOCK_MIN = 40;
    // какую долю текста должны покрыть найденные абзацы, чтобы им можно было верить
    private static final double PARAGRAPHS_COVERAGE = 0.8;
    // тело статьи с разметкой: Прайм, Банк России
    private static final List<String> BODY_SELECTORS = List.of(".article__body", ".landing-text");
    // Лишнее внутри тела статьи. Убирается со страницы до того, как из нее берутся текст и разметка: PrimaMedia
    // и ее сайты (UlanMedia, SakhalinMedia, MagadanMedia, EAOMedia) кладут в itemprop=articleBody ссылку
    // на прошлую статью, баннеры, врезки с другими статьями, карусель «по теме» и блок подписки. Баннеры,
    // карусель и подписку сайт помечает классом noprint – не для печати
    private static final String CLUTTER = ".noprint, [data-type=banner], .io-article-body .page-content__related, "
            + ".io-article-body .incut";
    private static final Pattern IMAGE_LINK = Pattern.compile("\\.(jpe?g|png|webp|gif)(\\?|$)", Pattern.CASE_INSENSITIVE);

    public RssNewsParser(NewsPageRepository pageRepository, RawPageStorage rawPages, IndexingQueue indexingQueue) {
        super(pageRepository, rawPages, indexingQueue);
    }

    @Override
    public boolean supports(NewsSource source) {
        return "rss".equals(source.getKind());
    }

    @Override
    protected Document loadPage(String url) throws IOException {
        Document page = super.loadPage(url);
        dropClutter(page);
        return page;
    }

    /** Убирает лишнее (CLUTTER) из тел статьи на странице или из самого тела. */
    static void dropClutter(Element root) {
        List<Element> bodies = new ArrayList<>(root.select("[itemprop=articleBody]"));
        BODY_SELECTORS.forEach(selector -> bodies.addAll(root.select(selector)));
        if (root.is("[itemprop=articleBody]") || BODY_SELECTORS.stream().anyMatch(root::is)) bodies.add(root);
        bodies.forEach(body -> body.select(CLUTTER).remove());
    }

    @Override
    protected Document loadListing(String url) throws IOException {
        // ленты приходят как application/rss+xml, text/xml, а бывает и как text/html
        return connect(url).ignoreContentType(true).parser(Parser.xmlParser()).get();
    }

    @Override
    protected List<String> extractArticleLinks(Document listing, NewsSource source) {
        LinkedHashSet<String> links = new LinkedHashSet<>();
        for (Element item : listing.select("item")) {
            String link = childText(item, "link");
            if (link.isBlank()) continue;
            // рубрика есть в ленте: статьи из других рубрик даже не скачиваются
            List<String> categories = categories(item);
            if (!categories.isEmpty() && !accepts(source, categories)) continue;
            links.add(link);
        }
        return List.copyOf(links);
    }

    @Override
    protected Article readArticle(NewsSource source, Document listing, String url, long delayMs)
            throws IOException, InterruptedException {
        Element item = findItem(listing, url);
        String title = htmlToText(childText(item, "title"));
        OffsetDateTime publishedAt = parseFeedDate(childText(item, "pubDate"));
        String feedText = feedText(item);

        boolean fullTextInFeed = item.children().stream().anyMatch(child -> child.tagName().endsWith("full-text"));
        boolean categoryFromPage = !source.getCategories().isEmpty() && categories(item).isEmpty();
        if (fullTextInFeed && !categoryFromPage) {
            return new Article(title, feedText, publishedAt, item.outerHtml(), feedImage(item),
                    ArticleHtml.fromText(feedText));
        }

        if (delayMs > 0) Thread.sleep(delayMs);
        Document page = loadPage(url);
        // чужая рубрика: базовый парсер запомнит адрес и больше эту страницу не скачает
        if (categoryFromPage && !accepts(source, pageCategories(page))) return null;
        // в description бывает и анонс, и весь текст (Банк России): берется более длинный вариант
        String pageText = extractText(page);
        String text = pageText.length() >= feedText.length() ? pageText : feedText;
        if (title.isBlank()) title = extractTitle(page);
        if (publishedAt == null) publishedAt = extractPublishedAt(page);
        String image = extractImage(page);
        String html = extractHtml(page);
        return new Article(title, text, publishedAt, page.outerHtml(), image != null ? image : feedImage(item),
                html != null ? html : ArticleHtml.fromText(text));
    }

    /**
     * Тело статьи: .article__body у Прайма, .landing-text у Банка России, блок публикации у URA.RU (каждый
     * абзац там в своем элементе content_news-publication-content__element), иначе микроразметка articleBody.
     */
    @Override
    protected Element articleBody(Document page) {
        for (String selector : BODY_SELECTORS) {
            Element body = page.selectFirst(selector);
            if (body != null) return body;
        }
        Element element = page.selectFirst("[class*=news-publication-content__element]");
        if (element != null) return element.parent();
        return page.selectFirst("[itemprop=articleBody]");
    }

    /**
     * Блок фото URA.RU – картинка, заголовок к ней и автор («Фото: ...») – становится figure с подписью.
     * Блок с заглушкой вместо фото убирается целиком, вместе с подписью «Срочная новость».
     */
    @Override
    protected void prepareBody(Element body, String url) {
        // сохраненная копия страницы (fromSaved) лишнего еще не лишилась
        dropClutter(body);
        // Фотогалерея PrimaMedia: браузер собирает ее из template, а он при чистке разметки удаляется, и от
        // галереи оставались ссылки «Фото 1 · Фото 2». Каждое фото становится figure, одинаковая подпись – одна
        for (Element slider : body.select(".img-slidernew")) {
            Map<String, String> photos = new LinkedHashMap<>();
            for (Element link : slider.select("a[href]")) {
                String src = link.absUrl("href");
                // у запасной ссылки «Фото 1» подписи нет, подпись берется у ссылки из template
                if (IMAGE_LINK.matcher(src).find()) {
                    photos.merge(src, link.attr("data-caption").trim(), (old, caption) -> old.isEmpty() ? caption : old);
                }
            }
            Element gallery = new Element("div");
            String previous = "";
            for (Map.Entry<String, String> photo : photos.entrySet()) {
                Element figure = gallery.appendElement("figure");
                figure.appendElement("img").attr("src", photo.getKey());
                if (!photo.getValue().isEmpty() && !photo.getValue().equals(previous)) {
                    figure.appendElement("figcaption").text(photo.getValue());
                }
                previous = photo.getValue();
            }
            slider.replaceWith(gallery);
        }
        for (Element block : body.select("[class*=image-element_news-content-image-element]")) {
            Element image = block.selectFirst("img");
            if (image == null) continue;
            if (PLACEHOLDER.matcher(image.attr("alt")).find()) {
                block.remove();
                continue;
            }
            Element figure = new Element("figure");
            figure.appendChild(image.clone());
            Element caption = figure.appendElement("figcaption");
            block.select("p").forEach(line -> caption.appendChild(line.clone()));
            block.replaceWith(figure);
        }
    }

    /** Картинка из элемента ленты: enclosure с типом image/* (РБК), media:content или media:thumbnail. */
    static String feedImage(Element item) {
        for (Element child : item.children()) {
            String tag = child.tagName();
            String type = child.attr("type");
            boolean image = tag.equals("enclosure") ? type.startsWith("image/")
                    : (tag.equals("media:content") || tag.equals("media:thumbnail"))
                      && (type.isBlank() || type.startsWith("image/")) && !"video".equals(child.attr("medium"));
            String url = image ? photoOrNull(child.attr("url")) : null;
            if (url != null) return url;
        }
        return null;
    }

    /** Сохраненная копия статьи – это страница или, если текст был в ленте, элемент ленты. */
    @Override
    public Saved fromSaved(String raw, String url) {
        if (raw.stripLeading().startsWith("<item")) {
            Element item = Jsoup.parse(raw, url, Parser.xmlParser()).selectFirst("item");
            if (item == null) return new Saved(null, null);
            String text = feedText(item);
            return new Saved(feedImage(item), ArticleHtml.fromText(text), savedText(text));
        }
        return super.fromSaved(raw, url);
    }

    /** С сохраненной страницы лишнее убирается так же, как при сборе (loadPage). */
    @Override
    protected Document parseSaved(String raw, String url) {
        Document page = super.parseSaved(raw, url);
        dropClutter(page);
        return page;
    }

    @Override
    protected String extractTitle(Document page) {
        String title = page.select("meta[property=og:title]").attr("content").trim();
        if (title.isBlank() && page.selectFirst("h1") != null) title = page.selectFirst("h1").text().trim();
        return title;
    }

    /** Текст статьи из разметки schema.org: микроразметка itemprop=articleBody или поле articleBody в JSON-LD. */
    @Override
    protected String extractText(Document page) {
        String text = "";
        for (Element body : page.select("[itemprop=articleBody]")) {
            text = longer(text, blocksText(body));
        }
        for (JsonNode article : schemaArticles(page)) {
            text = longer(text, htmlToText(article.path("articleBody").asText("")));
        }
        return withParagraphs(page, text);
    }

    /**
     * Абзацы для текста, который пришел одной строкой. У больших статей Прайма в микроразметке articleBody
     * весь текст без переводов строк, а на странице он разбит на блоки. Блоки – самые глубокие блочные
     * элементы страницы, текст которых целиком входит в текст статьи. Если они покрывают почти весь текст,
     * он собирается из них, иначе остается как был.
     */
    static String withParagraphs(Document page, String text) {
        if (text.length() < PARAGRAPHS_FROM || text.contains("\n")) return text;
        String flat = normalize(text);
        List<Element> blocks = new ArrayList<>();
        for (Element element : page.body().getAllElements()) {
            String block = normalize(element.text());
            if (!element.isBlock() || block.length() < BLOCK_MIN || block.length() > flat.length() * 0.9
                    || !flat.contains(block)) continue;
            // элементы идут сверху вниз, поэтому подошедший родитель уже в списке: оставляем только вложенный
            blocks.removeAll(element.parents());
            blocks.add(element);
        }
        List<String> texts = blocks.stream().map(element -> normalize(element.text())).toList();
        // блок, текст которого целиком есть в другом блоке (анонс повторяет начало первого абзаца), лишний;
        // из одинаковых остается первый
        List<String> paragraphs = new ArrayList<>();
        for (int i = 0; i < texts.size(); i++) {
            String block = texts.get(i);
            boolean repeated = false;
            for (int j = 0; j < texts.size() && !repeated; j++) {
                repeated = j != i && texts.get(j).contains(block) && (texts.get(j).length() > block.length() || j < i);
            }
            if (!repeated) paragraphs.add(block);
        }
        // абзацы в порядке страницы должны идти в тексте статьи друг за другом и покрывать почти весь текст
        int end = 0;
        int covered = 0;
        for (String paragraph : paragraphs) {
            int start = flat.indexOf(paragraph, end);
            if (start < 0) return text;
            end = start + paragraph.length();
            covered += paragraph.length();
        }
        return covered >= flat.length() * PARAGRAPHS_COVERAGE ? String.join("\n\n", paragraphs) : text;
    }

    private static String normalize(String value) {
        return value.replace(' ', ' ').replaceAll("\\s+", " ").trim();
    }

    /** Рубрики статьи из schema.org: about и articleSection в JSON-LD, articleSection в микроразметке. */
    private List<String> pageCategories(Document page) {
        List<String> categories = new ArrayList<>();
        for (JsonNode article : schemaArticles(page)) {
            for (JsonNode about : asList(article.path("about"))) {
                categories.add(about.isTextual() ? about.asText() : about.path("name").asText(""));
            }
            for (JsonNode section : asList(article.path("articleSection"))) {
                categories.add(section.asText(""));
            }
        }
        page.select("[itemprop=articleSection]").forEach(element -> categories.add(element.text()));
        return categories.stream().map(String::trim).filter(value -> !value.isBlank()).toList();
    }

    private static boolean accepts(NewsSource source, List<String> categories) {
        List<String> wanted = source.getCategories();
        return wanted.isEmpty() || categories.stream().anyMatch(
                category -> wanted.stream().anyMatch(category::equalsIgnoreCase));
    }

    private static Element findItem(Document listing, String url) {
        Element item = findItemOrNull(listing, url);
        if (item == null) throw new IllegalStateException("No feed item for " + url);
        return item;
    }

    private static Element findItemOrNull(Document listing, String url) {
        for (Element item : listing.select("item")) {
            if (url.equals(childText(item, "link"))) return item;
        }
        return null;
    }

    /**
     * Статья еще в ленте – читается как при сборе. Ушла из ленты – читается со страницы, если только лента
     * не отдает полный текст: тогда (РБК) сайт закрыт для collector и страница пустая, статья не перечитывается.
     */
    @Override
    protected Article rereadArticle(NewsSource source, Document listing, String url, long delayMs)
            throws IOException, InterruptedException {
        if (findItemOrNull(listing, url) != null) return readArticle(source, listing, url, delayMs);
        boolean fullTextFeed = listing.select("item").stream()
                .anyMatch(item -> item.children().stream().anyMatch(child -> child.tagName().endsWith("full-text")));
        if (fullTextFeed) return null;
        if (delayMs > 0) Thread.sleep(delayMs);
        Document page = loadPage(url);
        String text = extractText(page);
        String html = extractHtml(page);
        return new Article(extractTitle(page), text, extractPublishedAt(page), page.outerHtml(), extractImage(page),
                html != null ? html : ArticleHtml.fromText(text));
    }

    /** Поле элемента ленты. Поиск по имени тега, а не селектором: в лентах много полей с префиксами вроде rbc_news:. */
    private static String childText(Element item, String tag) {
        for (Element child : item.children()) {
            if (child.tagName().equals(tag)) return child.wholeText().trim();
        }
        return "";
    }

    private static List<String> categories(Element item) {
        return item.children().stream()
                .filter(child -> child.tagName().equals("category"))
                .map(child -> child.wholeText().trim())
                .filter(value -> !value.isBlank())
                .toList();
    }

    /** Самый длинный текст из полей ленты: полный текст, content:encoded или description. */
    private static String feedText(Element item) {
        String text = "";
        for (Element child : item.children()) {
            String tag = child.tagName();
            if (tag.endsWith("full-text") || tag.equals("content:encoded") || tag.equals("description")) {
                text = longer(text, htmlToText(child.wholeText()));
            }
        }
        return text;
    }

    /** Текст из HTML или из текста с HTML-сущностями (&laquo;, &nbsp;). */
    static String htmlToText(String html) {
        return blocksText(Jsoup.parseBodyFragment(html).body());
    }

    /** Абзацы через пустую строку: по тегам p, а если их нет, по переводам строк. */
    private static String blocksText(Element root) {
        var paragraphs = root.select("p");
        Stream<String> parts = paragraphs.isEmpty()
                ? root.wholeText().lines()
                : paragraphs.stream().map(Element::text);
        return parts.map(part -> part.replace(' ', ' ').trim())
                .filter(part -> !part.isBlank())
                .collect(Collectors.joining("\n\n"));
    }

    /** Дата в RSS по RFC 822 («Mon, 02 Nov 2026 14:03:41 +0300»), запасной вариант ISO 8601. */
    private static OffsetDateTime parseFeedDate(String value) {
        if (value.isBlank()) return null;
        try {
            return OffsetDateTime.parse(value.trim(), DateTimeFormatter.RFC_1123_DATE_TIME);
        } catch (DateTimeParseException ex) {
            return parseDate(value);
        }
    }

    private static String longer(String current, String candidate) {
        return candidate.length() > current.length() ? candidate : current;
    }
}
