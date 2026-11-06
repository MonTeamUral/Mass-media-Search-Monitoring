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
import static org.junit.jupiter.api.Assertions.assertFalse;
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
                <enclosure url="https://img.test/rbc/1.jpeg" type="image/jpeg" length="0" />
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
        // картинка из enclosure ленты, сама картинка не скачивается
        assertEquals("https://img.test/rbc/1.jpeg", article.imageUrl());
        // текст длиннее порога нет: разметки у такой короткой статьи нет
        assertNull(article.html());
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

    @Test
    void paragraphsFromPageBlocksWhenMicrodataIsOneLine() {
        List<String> paragraphs = List.of(
                "МОСКВА, 3 ноя - ПРАЙМ. Идея властей прибалтийских стран запретить транзит российского зерна через "
                        + "территорию Евросоюза не может быть реализована, считают опрошенные эксперты.",
                "Однако дискуссия обнажила глубокий раскол внутри ЕС: одни видят в этом инструмент давления, "
                        + "другие прямую угрозу собственной экономике и продовольственной безопасности.",
                "По оценке аналитиков, запрет ударил бы прежде всего по портам самих прибалтийских стран, "
                        + "которые зарабатывают на перевалке грузов, и по их региональным бюджетам.",
                "Европейская комиссия пока не дала оценку инициативе, а решение потребует согласия всех стран союза, "
                        + "чего в ближайшие месяцы ожидать не приходится, заключают эксперты.");
        String blocks = paragraphs.stream()
                .map(paragraph -> "<div class=\"article__text\">" + paragraph.replace("транзит", "<a href=\"/t\">транзит</a>") + "</div>")
                .reduce("", String::concat);
        // анонс повторяет начало первого абзаца, микроразметка – весь текст одной строкой
        Document page = Jsoup.parse("<html><body><div class=\"article__announce\">" + paragraphs.get(0).substring(0, 90)
                + "</div><div itemprop=\"articleBody\" hidden>" + String.join(" ", paragraphs) + "</div>"
                + "<div class=\"article__body\">" + blocks + "</div><div>Подписывайтесь на наш канал в мессенджере</div>"
                + "</body></html>");

        assertEquals(String.join("\n\n", paragraphs), parser.extractText(page));
    }

    @Test
    void oneLineTextStaysWhenPageBlocksDoNotCoverIt() {
        String body = "Длинный текст статьи без абзацев. ".repeat(40).trim();
        Document page = Jsoup.parse("<html><body><div itemprop=\"articleBody\">" + body + "</div>"
                + "<p>Посторонний блок, которого нет в тексте статьи, но он достаточно длинный.</p></body></html>");

        assertEquals(body, parser.extractText(page));
    }

    @Test
    void imageIsTakenFromOgImage() {
        Document page = Jsoup.parse("""
                <html><head><meta property="og:image" content="https://cdn.test/photo/L-1200.jpg"></head></html>""",
                "https://news.test/6");

        assertEquals("https://cdn.test/photo/L-1200.jpg", parser.extractImage(page));
    }

    @Test
    void cardsLogosAndSiteSplashAreNotPhotos() {
        // у Прайма в og:image карточка с заголовком, в микроразметке логотип: фото у статьи нет
        Document prime = Jsoup.parse("""
                <html><head><meta property="og:image" content="https://img.test/images/sharing/article/rus/1.jpg?2">
                <meta itemprop="image" content="https://img.test/i/export/logo.png"></head></html>""", "https://news.test/7");
        // у Банка России одна заставка на все пресс-релизы, адрес относительный
        Document bank = Jsoup.parse("""
                <html><head><meta property="og:image" content="/common/images/share-1.jpg"></head></html>""",
                "https://www.cbr.ru/press/pr/?file=1");

        assertNull(parser.extractImage(prime));
        assertNull(parser.extractImage(bank));
    }

    @Test
    void articleImageFromJsonLdWhenOgImageIsACard() {
        Document page = Jsoup.parse("""
                <html><head><meta property="og:image" content="https://img.test/images/sharing/1.jpg">
                <script type="application/ld+json">
                {"@type": "NewsArticle", "publisher": {"logo": "https://img.test/logo.png"},
                 "image": [{"@type": "ImageObject", "contentUrl": "/photos/XL-1440.webp"}]}
                </script></head></html>""", "https://news.test/8");

        assertEquals("https://news.test/photos/XL-1440.webp", parser.extractImage(page));
    }

    @Test
    void articlePhotoFromJsonLdIsPreferredToOgImage() {
        // URA.RU: в og:image карточка с заголовком поверх фото, в JSON-LD статьи само фото
        Document page = Jsoup.parse("""
                <html><head><meta property="og:image" content="https://cdn.test/1/rh8ith/L-1200.1.9.jpg">
                <script type="application/ld+json">
                {"@type": "NewsArticle", "image": [{"@type": "ImageObject", "contentUrl": "https://cdn.test/1/if0biz/XL-1440.1.5.webp"}]}
                </script></head></html>""", "https://news.test/10");

        assertEquals("https://cdn.test/1/if0biz/XL-1440.1.5.webp", parser.extractImage(page));
    }

    @Test
    void imageFromSavedFeedItemOrPage() {
        String item = feed.selectFirst("item").outerHtml();

        assertEquals("https://img.test/rbc/1.jpeg", parser.fromSaved(item, "https://news.test/1").imageUrl());
        assertEquals("https://cdn.test/p.jpg", parser.fromSaved(
                "<html><head><meta property=\"og:image\" content=\"https://cdn.test/p.jpg\"></head></html>",
                "https://news.test/9").imageUrl());
    }

    @Test
    void primeBodyWithMarkupInsteadOfHiddenMicrodata() {
        Document page = Jsoup.parse("""
                <html><body><div itemprop="articleBody" hidden>Весь текст одной строкой</div>
                <div class="article__body">
                  <div class="article__block" data-type="text"><div class="article__text">МОСКВА, 6 ноя – ПРАЙМ.
                    Импорт <a href="/20261106/1.html">вырос</a> на 5%, следует из данных ведомства за октябрь месяц.</div></div>
                  <div class="article__block" data-type="quote"><blockquote>Мы ожидаем роста и дальше, сказал аналитик.</blockquote></div>
                  <div class="article__block" data-type="banner" data-position="1"></div>
                </div></body></html>""", "https://1prime.ru/20261106/2.html");

        String html = parser.extractHtml(page);

        assertTrue(html.contains("<a href=\"https://1prime.ru/20261106/1.html\">вырос</a>"));
        assertTrue(html.contains("<blockquote>Мы ожидаем роста и дальше, сказал аналитик.</blockquote>"));
        assertFalse(html.contains("одной строкой"));
    }

    @Test
    void uraBodyIsParentOfPublicationElements() {
        Document page = Jsoup.parse("""
                <html><body><div class="detail_wrapper"><div class="content_news-publication-content__v2iuZ">
                  <p class="content_news-publication-content__element__eg4mc">Силовики накрыли подпольное казино в Тобольске,
                    сообщили в региональном управлении. Задержаны организаторы.</p>
                  <iframe class="content_news-publication-content__element__eg4mc"
                    src="https://vk.com/video_ext.php?oid=-212929382&amp;id=456280641"></iframe>
                </div></div><footer><p>Политика конфиденциальности</p></footer></body></html>""",
                "https://ura.news/news/1053141944");

        String html = parser.extractHtml(page);

        assertTrue(html.startsWith("<p>Силовики накрыли"));
        assertTrue(html.contains("<iframe src=\"https://vk.com/video_ext.php?oid=-212929382&amp;id=456280641\">"));
        assertFalse(html.contains("конфиденциальности"));
    }

    @Test
    void uraPhotoBlockBecomesFigureAndPlaceholderIsDropped() {
        String block = """
                <div class="content_news-publication-content__element__eg4mc image-element_news-content-image-element__Rgxkt">
                  <img alt="%s" src="https://cdn-img.ura.news/%s/M-760.1.5.webp">
                  <p class="image-element_news-content-image-element__title__CWkr3">%s</p>
                  <p class="image-element_news-content-image-element__description__GUGww">Фото: <span>© URA.RU</span></p>
                </div>""";
        String text = """
                <div class="content_news-publication-content__element__eg4mc text-element_news-publication-text-element__6Owg5">
                  <p>Житель аула Шенжий был ранен после атаки беспилотника, сообщил глава республики. Медики оперативно помогли ему.</p>
                </div>""";
        Document photo = Jsoup.parse("<html><body><div class=\"content_news-publication-content__v2iuZ\">"
                + block.formatted("Задержанные организаторы", "photo", "Задержанные организаторы") + text
                + "</div></body></html>", "https://ura.news/news/1");
        Document stub = Jsoup.parse("""
                <html><head><meta property="og:image" content="https://cdn-img.ura.news/stub/g0vkyn/L-1200.1.9.jpg">
                <script type="application/ld+json">
                {"@type": "NewsArticle", "image": [{"@type": "ImageObject", "contentUrl": "https://cdn-img.ura.news/stub/XL-1440.1.8.webp",
                 "description": "Срочная новость , заглушка, ура ру, Срочная новость"}]}
                </script></head><body><div class="content_news-publication-content__v2iuZ">"""
                + block.formatted("Срочная новость , заглушка, ура ру, Срочная новость", "stub", "Срочная новость") + text
                + "</div></body></html>", "https://ura.news/news/2");

        assertTrue(parser.extractHtml(photo).startsWith("<figure><img alt=\"Задержанные организаторы\" "
                + "src=\"https://cdn-img.ura.news/photo/M-760.1.5.webp\"><figcaption><p>Задержанные организаторы</p>"
                + "<p>Фото: © URA.RU</p></figcaption></figure>"));
        String stubHtml = parser.extractHtml(stub);
        assertTrue(stubHtml.startsWith("<p>Житель аула Шенжий"));
        assertFalse(stubHtml.contains("заглушка") || stubHtml.contains("Срочная новость"));
        // заглушку не берет и картинка статьи, в том числе из og:image, где она карточкой с заголовком
        assertNull(parser.extractImage(stub));
    }

    @Test
    void savedFeedItemWithFullTextGivesParagraphs() {
        Document longFeed = Jsoup.parse("""
                <item><title>Ставка</title><link>https://news.test/11</link>
                <rbc_news:full-text>Первый абзац достаточно длинный, чтобы его сохранили как тело статьи с разметкой.

                Второй абзац тоже есть, и в нем продолжение новости.</rbc_news:full-text></item>""", "", Parser.xmlParser());

        var saved = parser.fromSaved(longFeed.selectFirst("item").outerHtml(), "https://news.test/11");

        assertEquals("<p>Первый абзац достаточно длинный, чтобы его сохранили как тело статьи с разметкой.</p>"
                + "<p>Второй абзац тоже есть, и в нем продолжение новости.</p>", saved.html());
        assertNull(saved.imageUrl());
    }

    private static NewsSource source(String... categories) {
        NewsSource source = BeanUtils.instantiateClass(NewsSource.class);
        ReflectionTestUtils.setField(source, "kind", "rss");
        ReflectionTestUtils.setField(source, "categories", categories);
        return source;
    }
}
