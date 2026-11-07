package collector.search;

import org.junit.jupiter.api.Test;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class TrendsFeedTest {
    private static final String FEED = """
            <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
            <rss xmlns:atom="http://www.w3.org/2005/Atom" xmlns:ht="https://trends.google.com/trending/rss" version="2.0">
              <channel>
                <title>Daily Search Trends</title>
                <item>
                  <title>Ипотека</title>
                  <ht:approx_traffic>500+</ht:approx_traffic>
                  <pubDate>Fri, 6 Nov 2026 16:00:00 -0800</pubDate>
                  <ht:news_item>
                    <ht:news_item_title>Ипотека рухнула почти вдвое в октябре</ht:news_item_title>
                    <ht:news_item_url>https://news.test/1</ht:news_item_url>
                    <ht:news_item_source>news.test</ht:news_item_source>
                  </ht:news_item>
                  <ht:news_item>
                    <ht:news_item_title>Paraguay&apos;s &quot;crisis&quot;</ht:news_item_title>
                    <ht:news_item_url>https://news.test/2</ht:news_item_url>
                    <ht:news_item_source>Euronews.com</ht:news_item_source>
                  </ht:news_item>
                </item>
                <item>
                  <title>Енисей – Динамо</title>
                  <ht:approx_traffic>10K+</ht:approx_traffic>
                  <pubDate>Sat, 7 Nov 2026 01:10:00 -0800</pubDate>
                </item>
                <item>
                  <title>  </title>
                  <ht:approx_traffic>100+</ht:approx_traffic>
                </item>
              </channel>
            </rss>
            """;

    @Test
    void parsesQueriesTrafficDatesAndNews() {
        List<TrendsFeed.Trend> trends = TrendsFeed.parse(FEED);

        assertEquals(2, trends.size(), "пустой запрос пропускается");
        TrendsFeed.Trend mortgage = trends.get(0);
        assertEquals("ипотека", mortgage.query());
        assertEquals(500, mortgage.traffic());
        assertEquals(OffsetDateTime.of(2026, 11, 7, 0, 0, 0, 0, ZoneOffset.UTC),
                mortgage.startedAt().withOffsetSameInstant(ZoneOffset.UTC));
        assertEquals(2, mortgage.news().size());
        assertEquals(new TrendsFeed.News("Paraguay's \"crisis\"", "https://news.test/2", "Euronews.com"),
                mortgage.news().get(1));

        TrendsFeed.Trend match = trends.get(1);
        assertEquals("енисей динамо", match.query());
        assertEquals(10_000, match.traffic());
        assertTrue(match.news().isEmpty());
    }

    @Test
    void normalizesQueries() {
        assertEquals("лидия федосеева-шукшина", TrendsFeed.normalize("Лидия Федосеева-Шукшина"));
        assertEquals("елка цена 2026", TrendsFeed.normalize("«Ёлка»: цена, 2026?"));
        assertEquals("vk.com вход", TrendsFeed.normalize("vk.com - вход."));
        assertEquals("", TrendsFeed.normalize(null));
    }

    @Test
    void readsTrafficAndDates() {
        assertEquals(2000, TrendsFeed.traffic("2000+"));
        assertEquals(1_000_000, TrendsFeed.traffic("1M+"));
        assertEquals(0, TrendsFeed.traffic(""));
        assertNull(TrendsFeed.date("вчера"));
    }

    @Test
    void dayIsCountedInMoscowTime() {
        // 16:00 по Калифорнии 6 ноября – 03:00 по Москве 7 ноября
        OffsetDateTime started = OffsetDateTime.of(2026, 11, 6, 16, 0, 0, 0, ZoneOffset.ofHours(-8));
        assertEquals(LocalDate.of(2026, 11, 7), TrendsCollector.day(started));
    }
}
