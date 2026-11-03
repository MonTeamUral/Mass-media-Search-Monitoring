package collector.parser;

import collector.entity.NewsSource;
import org.jsoup.Connection;
import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import collector.entity.NewsPage;
import collector.repository.NewsPageRepository;
import collector.pipeline.IndexingQueue;
import collector.pipeline.RawPageStorage;

import java.io.IOException;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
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
                    Article article = readArticle(source, listing, articleUrl, delayMs);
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
                    NewsPage page = pageRepository.save(
                            new NewsPage(article.title(), article.text(), source, articleUrl, publishedAt, rawKey));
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
            return new ParseResult(source.getName(), found, saved, skipped, filtered, failed, null);
        } catch (IOException | RuntimeException ex) {
            log.warn("Failed source {}: {}", source.getUrl(), ex.toString());
            return new ParseResult(source.getName(), found, saved, skipped, filtered, failed, ex.getMessage());
        }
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
        return new Article(extractTitle(page), extractText(page), extractPublishedAt(page), page.outerHtml());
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

    protected static OffsetDateTime parseDate(String value) {
        try {
            return OffsetDateTime.parse(value.trim());
        } catch (DateTimeParseException ex) {
            return null;
        }
    }

    /** Статья перед сохранением. raw – то, что уходит копией в S3: страница статьи или элемент ленты. */
    public record Article(String title, String text, OffsetDateTime publishedAt, String raw) { }

    /** filtered: статьи не из нужных рубрик источника. */
    public record ParseResult(String source, int linksFound, int saved, int alreadyExists, int filtered, int failed,
                              String error) { }
}
