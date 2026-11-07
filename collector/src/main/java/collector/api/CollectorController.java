package collector.api;

import collector.parser.AbstractNewsParser;
import collector.pipeline.CollectorService;
import collector.pipeline.SavedPageBackfill;
import collector.search.TrendsCollector;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/collector")
public class CollectorController {
    private final CollectorService collector;
    private final SavedPageBackfill backfill;
    private final TrendsCollector trends;

    public CollectorController(CollectorService collector, SavedPageBackfill backfill, TrendsCollector trends) {
        this.collector = collector;
        this.backfill = backfill;
        this.trends = trends;
    }

    /** Внеочередной обход источников; по расписанию он и так идёт раз в 15 минут. */
    @PostMapping("/run")
    public List<AbstractNewsParser.ParseResult> run() {
        return collector.runAll();
    }

    /**
     * Перечитать короткие статьи за последние hours часов: обычный обход перечитывает только последние 12 часов.
     * Отвечает, сколько статей обновилось у каждого источника.
     */
    @PostMapping("/refresh-short")
    public Map<String, String> refreshShort(@RequestParam(defaultValue = "72") int hours) {
        return collector.refreshShortAll(hours);
    }

    /** Тело с разметкой и картинки для уже собранных статей: по сохраненным копиям, без запросов к сайтам. */
    @PostMapping("/backfill")
    public SavedPageBackfill.Result backfill() {
        return backfill.run();
    }

    /** Внеочередной сбор поисковых запросов из Google Trends; по расписанию он идет раз в час. */
    @PostMapping("/search-trends")
    public List<TrendsCollector.Result> searchTrends() {
        return trends.runAll();
    }
}
