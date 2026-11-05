package collector.api;

import collector.parser.AbstractNewsParser;
import collector.pipeline.CollectorService;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/collector")
public class CollectorController {
    private final CollectorService collector;

    public CollectorController(CollectorService collector) {
        this.collector = collector;
    }

    /** Внеочередной обход источников; по расписанию он и так идёт раз в 15 минут. */
    @PostMapping("/run")
    public List<AbstractNewsParser.ParseResult> run() {
        return collector.runAll();
    }
}
