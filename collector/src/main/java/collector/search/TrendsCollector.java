package collector.search;

import org.jsoup.Jsoup;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.locks.ReentrantLock;

/**
 * Сбор взлетевших поисковых запросов из Google Trends: вся Россия и регионы пользователей. Раз в час
 * и по запросу POST /api/collector/search-trends. Мусор отсеивает и запросы размечает ai-worker.
 */
@Service
public class TrendsCollector {
    private static final Logger log = LoggerFactory.getLogger(TrendsCollector.class);
    public static final String PROVIDER = "google_trends";
    private static final String COUNTRY = "RU";
    // день запроса считается по московскому времени, как и в кабинете
    private static final ZoneId MOSCOW = ZoneId.of("Europe/Moscow");

    public record Result(String region, int trends, int added, String error) { }

    private final SearchQueryStore store;
    private final boolean enabled;
    private final String url;
    private final List<String> configuredRegions;
    private final long delayMs;
    private final ReentrantLock running = new ReentrantLock();

    public TrendsCollector(SearchQueryStore store,
                           @Value("${search.trends.enabled:true}") boolean enabled,
                           @Value("${search.trends.url:https://trends.google.com/trending/rss}") String url,
                           @Value("${search.trends.regions:66}") String regions,
                           @Value("${search.trends.delay-ms:2000}") long delayMs) {
        this.store = store;
        this.enabled = enabled;
        this.url = url;
        this.configuredRegions = Arrays.stream(regions.split(","))
                .map(String::trim).filter(code -> !code.isEmpty()).toList();
        this.delayMs = delayMs;
    }

    @Scheduled(initialDelayString = "${search.trends.initial-delay-ms:60000}",
               fixedDelayString = "${search.trends.interval-ms:3600000}")
    public void runOnSchedule() {
        if (!enabled) return;
        List<Result> results = runAll();
        log.info("Поисковые запросы Google Trends: {}", results);
    }

    public List<Result> runAll() {
        if (!running.tryLock()) return List.of(new Result("all", 0, 0, "Сбор уже идет"));
        try {
            // null – вся Россия
            Map<String, String> geos = new LinkedHashMap<>();
            geos.put(null, COUNTRY);
            geos.putAll(store.trendsRegions(configuredRegions));

            List<Result> results = new ArrayList<>();
            boolean first = true;
            for (Map.Entry<String, String> entry : geos.entrySet()) {
                if (!first) Thread.sleep(delayMs);
                first = false;
                results.add(collect(entry.getKey(), entry.getValue()));
            }
            return results;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            return List.of(new Result("all", 0, 0, "Interrupted"));
        } finally {
            running.unlock();
        }
    }

    private Result collect(String regionCode, String geo) {
        String region = regionCode == null ? COUNTRY : regionCode;
        try {
            List<TrendsFeed.Trend> trends = TrendsFeed.parse(fetch(geo));
            int added = 0;
            for (TrendsFeed.Trend trend : trends) {
                if (store.save(PROVIDER, regionCode, trend, day(trend.startedAt()))) added++;
            }
            return new Result(region, trends.size(), added, null);
        } catch (Exception ex) {
            log.warn("Google Trends, регион {}: {}", region, ex.toString());
            return new Result(region, 0, 0, ex.toString());
        }
    }

    protected String fetch(String geo) throws IOException {
        return Jsoup.connect(url + "?geo=" + URLEncoder.encode(geo, StandardCharsets.UTF_8))
                .userAgent("Mozilla/5.0 (compatible; MSMMCollector/0.2; educational project)")
                .ignoreContentType(true)
                .timeout(15_000)
                .execute()
                .body();
    }

    static LocalDate day(OffsetDateTime startedAt) {
        return (startedAt == null ? OffsetDateTime.now() : startedAt).atZoneSameInstant(MOSCOW).toLocalDate();
    }
}
