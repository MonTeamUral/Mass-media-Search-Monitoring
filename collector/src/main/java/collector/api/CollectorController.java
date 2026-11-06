package collector.api;

import collector.parser.AbstractNewsParser;
import collector.pipeline.CollectorService;
import collector.pipeline.ImageBackfill;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/collector")
public class CollectorController {
    private final CollectorService collector;
    private final ImageBackfill imageBackfill;

    public CollectorController(CollectorService collector, ImageBackfill imageBackfill) {
        this.collector = collector;
        this.imageBackfill = imageBackfill;
    }

    /** Внеочередной обход источников; по расписанию он и так идёт раз в 15 минут. */
    @PostMapping("/run")
    public List<AbstractNewsParser.ParseResult> run() {
        return collector.runAll();
    }

    /** Картинки для статей, собранных до того, как collector стал их запоминать: по сохраненным копиям. */
    @PostMapping("/backfill-images")
    public ImageBackfill.Result backfillImages() {
        return imageBackfill.run();
    }
}
