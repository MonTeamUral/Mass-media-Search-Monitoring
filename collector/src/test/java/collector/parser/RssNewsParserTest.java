package collector.parser;

import collector.entity.NewsPage;
import collector.entity.NewsSource;
import collector.pipeline.IndexingQueue;
import collector.pipeline.RawPageStorage;
import collector.repository.NewsPageRepository;
import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.jsoup.parser.Parser;
import org.junit.jupiter.api.Test;
import org.springframework.beans.BeanUtils;
import org.springframework.test.util.ReflectionTestUtils;

import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class RssNewsParserTest {
    private static final String FEED = """
            <?xml version="1.0" encoding="UTF-8"?>
            <rss xmlns:rbc_news="https://www.rbc.ru" version="2.0"><channel>
              <item>
                <title><![CDATA[Ставка осталась прежней]]></title>
                <link>https://news.test/1</link>
                <pubDate>Mon, 02 Nov 2026 14:03:41 +0300</pubDate>
                <category>Финансы</category>
                <description>Анонс</description>
                <rbc_news:full-text>Первый абзац &amp;laquo;в кавычках&amp;raquo;.

            Второй абзац.</rbc_news:full-text>
              </item>
              <item>
                <title>Матч закончился вничью</title>
                <link>https://news.test/2</link>
                <category>Спорт</category>
                <rbc_news:full-text>Про футбол.</rbc_news:full-text>
              </item>
              <item>
                <title>Бюджет области</title>
                <link>https://news.test/3</link>
                <pubDate>Mon, 02 Nov 2026 16:06:57 +0500</pubDate>
                <description>&lt;p&gt;Первый абзац.&lt;/p&gt;&lt;p&gt;Читать далее&lt;/p&gt;</description>
              </item>
              <item>
                <title>Котики</title>
                <link>https://news.test/4</link>
                <description>Анонс про котиков</description>
              </item>
            </channel></rss>
            """;

    private static final Map<String, String> PAGES = Map.of(
            "https://news.test/3", """
                    <html><head><script type="application/ld+json">
                    {"@context": "https://schema.org", "@type": "NewsArticle", "about": [{"@type": "Thing", "name": "Экономика"}],
                     "articleBody": "Власти опубликовали проект бюджета на&nbsp;2027 год.\\nДефицит снова будет."}
                    </script></head><body><h1>Бюджет области</h1></body></html>""",
            "https://news.test/4", """
                    <html><head><script type="application/ld+json">
                    {"@type": "NewsArticle", "about": [{"name": "Общество"}], "articleBody": "Про котиков."}
                    </script></head><body></body></html>""",
            "https://news.test/5", """
                    <html><body><div itemprop="articleBody">МОСКВА, 2 ноя - ПРАЙМ. Импорт вырос.
                    Поставки обновили рекорд.</div></body></html>""");

    private final List<String> loaded = new ArrayList<>();
    private final RssNewsParser parser = new RssNewsParser(null, null, null) {
        @Override
        protected Document loadPage(String url) {
            loaded.add(url);
            return Jsoup.parse(PAGES.get(url), url);
        }
    };
    private final Document feed = Jsoup.parse(FEED, "", Parser.xmlParser());

    @Test
    void feedCategoriesFilterLinksBeforeDownloading() {
        NewsSource source = source("Финансы", "Экономика");

        // спорт отсеян по рубрике из ленты, у статей 3 и 4 рубрики в ленте нет
        assertEquals(List.of("https://news.test/1", "https://news.test/3", "https://news.test/4"),
                parser.extractArticleLinks(feed, source));
    }

    @Test
    void fullTextFromFeedWithoutLoadingPage() throws Exception {
        var article = parser.readArticle(source("Финансы"), feed, "https://news.test/1", 0);

        assertEquals("Ставка осталась прежней", article.title());
        assertEquals("Первый абзац «в кавычках».\n\nВторой абзац.", article.text());
        assertEquals(OffsetDateTime.parse("2026-11-02T14:03:41+03:00"), article.publishedAt());
        assertTrue(loaded.isEmpty());
    }

    @Test
    void categoryAndTextFromPageWhenFeedHasNone() throws Exception {
        NewsSource source = source("Экономика", "Финансы");

        var article = parser.readArticle(source, feed, "https://news.test/3", 0);
        assertEquals("Власти опубликовали проект бюджета на 2027 год.\n\nДефицит снова будет.", article.text());
        assertEquals(OffsetDateTime.parse("2026-11-02T16:06:57+05:00"), article.publishedAt());

        // статья из чужой рубрики не сохраняется
        assertNull(parser.readArticle(source, feed, "https://news.test/4", 0));
    }

    @Test
    void limitCountsOnlyDownloadedArticlesAndIgnoredAreNotDownloadedAgain() {
        Set<String> savedUrls = new HashSet<>(Set.of("https://news.test/1"));
        NewsPageRepository pages = mock(NewsPageRepository.class);
        when(pages.existsByUrl(anyString())).thenAnswer(call -> savedUrls.contains(call.<String>getArgument(0)));
        when(pages.save(any(NewsPage.class))).thenAnswer(call -> {
            NewsPage page = call.getArgument(0);
            ReflectionTestUtils.setField(page, "id", 100L);
            savedUrls.add(page.getUrl());
            return page;
        });
        IndexingQueue queue = mock(IndexingQueue.class);
        RssNewsParser parser = new RssNewsParser(pages, mock(RawPageStorage.class), queue) {
            @Override
            protected Document loadListing(String url) {
                return feed;
            }

            @Override
            protected Document loadPage(String url) {
                loaded.add(url);
                return Jsoup.parse(PAGES.get(url), url);
            }
        };
        NewsSource source = source("Экономика", "Финансы");
        ReflectionTestUtils.setField(source, "id", 7L);

        // статья 1 уже в базе и в лимит не входит: скачивается следующая, 3
        var first = parser.parse(source, 1, 0);
        assertEquals(1, first.saved());
        assertEquals(1, first.alreadyExists());
        verify(queue).publish(100L);

        // на следующем обходе дочитывается 4, она из чужой рубрики
        assertEquals(1, parser.parse(source, 1, 0).filtered());

        // третий обход ничего не скачивает
        var third = parser.parse(source, 1, 0);
        assertEquals(3, third.alreadyExists());
        assertEquals(List.of("https://news.test/3", "https://news.test/4"), loaded);
    }

    @Test
    void textFromMicrodata() {
        Document page = Jsoup.parse(PAGES.get("https://news.test/5"));

        assertEquals("МОСКВА, 2 ноя - ПРАЙМ. Импорт вырос.\n\nПоставки обновили рекорд.", parser.extractText(page));
    }

    private static NewsSource source(String... categories) {
        NewsSource source = BeanUtils.instantiateClass(NewsSource.class);
        ReflectionTestUtils.setField(source, "kind", "rss");
        ReflectionTestUtils.setField(source, "categories", categories);
        return source;
    }
}
