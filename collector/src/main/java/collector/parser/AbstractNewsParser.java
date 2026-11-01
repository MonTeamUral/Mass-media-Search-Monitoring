package collector.parser;

import collector.entity.NewsSource;
import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import collector.entity.NewsPage;
import collector.repository.NewsPageRepository;

import java.io.IOException;
import java.time.OffsetDateTime;
import java.util.List;

/** Template Method: общий алгоритм, конкретный парсер задаёт правила извлечения. */
public abstract class AbstractNewsParser {
    private static final Logger log = LoggerFactory.getLogger(AbstractNewsParser.class);
    private final NewsPageRepository pageRepository;

    protected AbstractNewsParser(NewsPageRepository pageRepository) {
        this.pageRepository = pageRepository;
    }

    /** Позволяет добавить другой тип сайта без изменения контроллера. */
    public abstract boolean supports(NewsSource source);

    public final ParseResult parse(NewsSource source, int maxArticles, long delayMs) {
        int found = 0;
        int saved = 0;
        int skipped = 0;
        int failed = 0;

        try {
            Document listing = loadPage(source.getUrl());
            List<String> articleUrls = extractArticleLinks(listing, source.getUrl());
            found = articleUrls.size();

            for (String articleUrl : articleUrls.stream().limit(maxArticles).toList()) {
                try {
                    if (pageRepository.existsByUrl(articleUrl)) {
                        skipped++;
                        continue;
                    }

                    if (delayMs > 0) Thread.sleep(delayMs);
                    Document article = loadPage(articleUrl);
                    String title = extractTitle(article);
                    String text = extractText(article);

                    if (title.isBlank() || text.isBlank()) {
                        log.warn("Missing title or content: {}", articleUrl);
                        failed++;
                        continue;
                    }

                    // в news дата публикации обязательна: если на странице её нет, берём время сбора
                    OffsetDateTime publishedAt = extractPublishedAt(article);
                    if (publishedAt == null) {
                        log.info("No publication date, using collection time: {}", articleUrl);
                        publishedAt = OffsetDateTime.now();
                    }

                    pageRepository.save(new NewsPage(title, text, source, articleUrl, publishedAt));
                    saved++;
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    return new ParseResult(source.getName(), found, saved, skipped, failed + 1,
                            "Interrupted");
                } catch (IOException | RuntimeException ex) {
                    failed++;
                    log.warn("Failed article {}: {}", articleUrl, ex.toString());
                }
            }
            return new ParseResult(source.getName(), found, saved, skipped, failed, null);
        } catch (IOException | RuntimeException ex) {
            log.warn("Failed source {}: {}", source.getUrl(), ex.toString());
            return new ParseResult(source.getName(), found, saved, skipped, failed, ex.getMessage());
        }
    }

    protected Document loadPage(String url) throws IOException {
        return Jsoup.connect(url)
                .userAgent("Mozilla/5.0 (compatible; MSMMCollector/0.2; educational project)")
                .timeout(15_000)
                .get();
    }

    protected abstract List<String> extractArticleLinks(Document listing, String sourceUrl);
    protected abstract String extractTitle(Document article);
    protected abstract String extractText(Document article);

    /** Дата публикации статьи или null, если на странице её нет. */
    protected OffsetDateTime extractPublishedAt(Document article) {
        return null;
    }

    public record ParseResult(String source, int linksFound, int saved, int alreadyExists, int failed, String error) { }
}
