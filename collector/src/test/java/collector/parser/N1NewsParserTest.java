package collector.parser;

import collector.entity.NewsSource;
import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.junit.jupiter.api.Test;
import org.springframework.beans.BeanUtils;
import org.springframework.test.util.ReflectionTestUtils;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class N1NewsParserTest {
    private static final Document LISTING = Jsoup.parse("""
            <a href="/text/economics/2026/11/03/76123456/">Цены на бензин</a>
            <a href="/text/incidents/2026/11/03/76123457/">Пожар на складе</a>
            <a href="/text/gorod/2026/11/03/76123458/?from=main">Новый парк</a>
            <a href="/text/economics/">Раздел экономики</a>
            <a href="https://www.e1.ru/text/world/2026/11/03/76123459/">Чужой город</a>
            """, "https://74.ru/text/");

    private final N1NewsParser parser = new N1NewsParser(null, null, null);

    @Test
    void allNewsFeedTakesEveryRubricOfItsSite() {
        assertEquals(List.of("https://74.ru/text/economics/2026/11/03/76123456/",
                        "https://74.ru/text/incidents/2026/11/03/76123457/",
                        "https://74.ru/text/gorod/2026/11/03/76123458/"),
                parser.extractArticleLinks(LISTING, source("https://74.ru/text/")));
    }

    @Test
    void rubricSourceTakesOnlyItsRubric() {
        assertEquals(List.of("https://74.ru/text/economics/2026/11/03/76123456/"),
                parser.extractArticleLinks(LISTING, source("https://74.ru/text/economics/")));
    }

    @Test
    void supportsFeedAndRubricOfN1Sites() {
        assertTrue(parser.supports(source("https://74.ru/text/")));
        assertTrue(parser.supports(source("https://www.e1.ru/text/economics/")));
        assertFalse(parser.supports(source("https://74.ru/news/")));
    }

    @Test
    void photoFromArticleBodyInsteadOfOgCard() {
        Document page = Jsoup.parse("""
                <html><head><meta property="og:image" content="https://74.ru/html-to-img/og/abc/article-id1-16x9.jpg?1">
                </head><body><div id="articleBody"><figure>
                <img src="https://n1s1.test/d1/3d/656x438_1_photo.jpg"><img src="data:image/svg+xml,%3csvg%3e">
                </figure></div></body></html>""", "https://74.ru/text/economics/2026/11/06/1/");

        assertEquals("https://n1s1.test/d1/3d/656x438_1_photo.jpg", parser.extractImage(page));
    }

    @Test
    void noPhotoWhenOnlyCardWithTitle() {
        Document page = Jsoup.parse("""
                <html><head><meta property="og:image" content="https://www.e1.ru/html-to-img/og/x/article-id2-16x9.jpg">
                </head><body><div id="articleBody"><p>Текст без фото</p></div>
                <img class="avatar" src="https://n1s1.test/author/128x128.jpg"></body></html>""", "https://www.e1.ru/text/1/");

        assertNull(parser.extractImage(page));
    }

    @Test
    void bodyKeepsMarkupAndVideoBecomesLinkToSource() {
        String url = "https://74.ru/text/health/2026/11/05/76743686/";
        Document page = Jsoup.parse("""
                <html><body><div id="articleBody">
                  <div class="articleBlockViqeo_tWsmp"><div class="blockPreloader"><svg></svg></div>
                    <div data-image-caption><p>Алексей Ногинский / 63.RU</p></div></div>
                  <div data-article-block-text><p>Девушка выжила в <b>ДТП</b>, но ей нужна помощь
                    на <a href="/text/health/2026/11/01/1/">реабилитацию</a> после долгого лечения в больнице.</p></div>
                  <div data-creative="inread"><div data-creative-slot></div></div>
                  <div class="articleBlockImage"><figure><img src="https://n1s1.test/656x438_photo.jpg"></figure></div>
                </div></body></html>""", url);

        String html = parser.extractHtml(page);

        assertTrue(html.startsWith("<figure><p><a href=\"" + url + "\">Видео – смотреть в статье на сайте источника</a></p>"
                + "<figcaption>Алексей Ногинский / 63.RU</figcaption></figure>"));
        assertTrue(html.contains("<b>ДТП</b>"));
        assertTrue(html.contains("<a href=\"https://74.ru/text/health/2026/11/01/1/\">реабилитацию</a>"));
        assertTrue(html.contains("<img src=\"https://n1s1.test/656x438_photo.jpg\">"));
        assertFalse(html.contains("creative") || html.contains("svg"));
        // сама страница не меняется: ее копия уходит в Garage
        assertFalse(page.select("[class*=articleBlockViqeo]").isEmpty());
    }

    private static NewsSource source(String url) {
        NewsSource source = BeanUtils.instantiateClass(NewsSource.class);
        ReflectionTestUtils.setField(source, "kind", "html");
        ReflectionTestUtils.setField(source, "url", url);
        return source;
    }
}
