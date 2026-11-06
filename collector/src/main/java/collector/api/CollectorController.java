package collector.api;

import collector.parser.AbstractNewsParser;
import collector.pipeline.CollectorService;
import collector.pipeline.SavedPageBackfill;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/collector")
public class CollectorController {
    private final CollectorService collector;
    private final SavedPageBackfill backfill;

    public CollectorController(CollectorService collector, SavedPageBackfill backfill) {
        this.collector = collector;
        this.backfill = backfill;
    }

    /** Внеочередной обход источников; по расписанию он и так идёт раз в 15 минут. */
    @PostMapping("/run")
    public List<AbstractNewsParser.ParseResult> run() {
        return collector.runAll();
    }

    /** Тело с разметкой и картинки для уже собранных статей: по сохраненным копиям, без запросов к сайтам. */
    @PostMapping("/backfill")
    public SavedPageBackfill.Result backfill() {
        return backfill.run();
    }
}
