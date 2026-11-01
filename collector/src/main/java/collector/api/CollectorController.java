package collector.api;

import collector.entity.NewsSource;
import collector.parser.AbstractNewsParser;
import collector.repository.NewsSourceRepository;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.ArrayList;
import java.util.List;

@RestController
@RequestMapping("/api/collector")
public class CollectorController {
    private final NewsSourceRepository sourceRepository;
    private final List<AbstractNewsParser> parsers;
    private final int articlesPerSource;
    private final long delayMs;

    public CollectorController(NewsSourceRepository sourceRepository,
                               List<AbstractNewsParser> parsers,
                               @Value("${collector.articles:10}") int articlesPerSource,
                               @Value("${collector.delay:1000}") long delayMs) {
        this.sourceRepository = sourceRepository;
        this.parsers = parsers;
        this.articlesPerSource = articlesPerSource;
        this.delayMs = delayMs;
    }

    @PostMapping("/run")
    public List<AbstractNewsParser.ParseResult> run() {
        List<AbstractNewsParser.ParseResult> results = new ArrayList<>();
        // выключенные в sources источники не опрашиваются
        for (NewsSource source : sourceRepository.findAllByEnabledTrueOrderByIdAsc()) {
            AbstractNewsParser parser = parsers.stream()
                    .filter(candidate -> candidate.supports(source))
                    .findFirst().orElse(null);

            if (parser == null) {
                results.add(new AbstractNewsParser.ParseResult(source.getName(), 0, 0, 0, 0, "No parser supports this source"));
                continue;
            }
            results.add(parser.parse(source, articlesPerSource, delayMs));
        }
        return results;
    }
}
