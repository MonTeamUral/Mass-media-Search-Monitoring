package collector.pipeline;

import collector.entity.NewsSource;
import collector.parser.AbstractNewsParser;
import collector.repository.NewsSourceRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.locks.ReentrantLock;

/** Обход всех включённых источников: по расписанию и по запросу POST /api/collector/run. */
@Service
public class CollectorService {
    private static final Logger log = LoggerFactory.getLogger(CollectorService.class);

    private final NewsSourceRepository sourceRepository;
    private final List<AbstractNewsParser> parsers;
    private final int articlesPerSource;
    private final long delayMs;
    // расписание и ручной запуск не должны обходить источники одновременно
    private final ReentrantLock running = new ReentrantLock();

    public CollectorService(NewsSourceRepository sourceRepository,
                            List<AbstractNewsParser> parsers,
                            @Value("${collector.articles:10}") int articlesPerSource,
                            @Value("${collector.delay:1000}") long delayMs) {
        this.sourceRepository = sourceRepository;
        this.parsers = parsers;
        this.articlesPerSource = articlesPerSource;
        this.delayMs = delayMs;
    }

    @Scheduled(initialDelayString = "${collector.initial-delay-ms:30000}",
               fixedDelayString = "${collector.interval-ms:900000}")
    public void runOnSchedule() {
        List<AbstractNewsParser.ParseResult> results = runAll();
        int saved = results.stream().mapToInt(AbstractNewsParser.ParseResult::saved).sum();
        log.info("Обход источников по расписанию: сохранено новых статей {}, итог по источникам {}", saved, results);
    }

    /**
     * Разовое перечитывание коротких статей за последние hours часов (POST /api/collector/refresh-short):
     * для статей, собранных до того, как collector стал их перечитывать. Возвращает, сколько статей обновилось
     * у каждого источника, или текст ошибки.
     */
    public Map<String, String> refreshShortAll(int hours) {
        if (!running.tryLock()) return Map.of("all", "Обход уже идет");
        try {
            Map<String, String> results = new LinkedHashMap<>();
            for (NewsSource source : sourceRepository.findAllByEnabledTrueOrderByIdAsc()) {
                AbstractNewsParser parser = parsers.stream()
                        .filter(candidate -> candidate.supports(source)).findFirst().orElse(null);
                if (parser == null) continue;
                try {
                    int refreshed = parser.refreshShort(source, parser.listingOf(source), Duration.ofHours(hours),
                            Integer.MAX_VALUE, delayMs);
                    results.put(source.getName(), String.valueOf(refreshed));
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    results.put(source.getName(), "Interrupted");
                    break;
                } catch (Exception ex) {
                    results.put(source.getName(), ex.toString());
                }
            }
            return results;
        } finally {
            running.unlock();
        }
    }

    public List<AbstractNewsParser.ParseResult> runAll() {
        if (!running.tryLock()) {
            return List.of(new AbstractNewsParser.ParseResult("all", 0, 0, 0, 0, 0, "Обход уже идёт"));
        }
        try {
            List<AbstractNewsParser.ParseResult> results = new ArrayList<>();
            // выключенные в sources источники не опрашиваются
            for (NewsSource source : sourceRepository.findAllByEnabledTrueOrderByIdAsc()) {
                AbstractNewsParser parser = parsers.stream()
                        .filter(candidate -> candidate.supports(source))
                        .findFirst().orElse(null);

                if (parser == null) {
                    results.add(new AbstractNewsParser.ParseResult(source.getName(), 0, 0, 0, 0, 0, "No parser supports this source"));
                    continue;
                }
                results.add(parser.parse(source, articlesPerSource, delayMs));
                sourceRepository.markPolled(source.getId());
            }
            return results;
        } finally {
            running.unlock();
        }
    }
}
