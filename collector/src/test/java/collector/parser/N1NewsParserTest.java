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

    private static NewsSource source(String url) {
        NewsSource source = BeanUtils.instantiateClass(NewsSource.class);
        ReflectionTestUtils.setField(source, "kind", "html");
        ReflectionTestUtils.setField(source, "url", url);
        return source;
    }
}
