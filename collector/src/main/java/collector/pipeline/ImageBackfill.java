package collector.pipeline;

import collector.entity.NewsPage;
import collector.entity.NewsSource;
import collector.parser.AbstractNewsParser;
import collector.repository.NewsPageRepository;
import collector.repository.NewsSourceRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

/**
 * Картинки для статей, собранных до того, как collector стал их запоминать (POST /api/collector/backfill-images).
 * Адрес картинки берется из сохраненной копии статьи в Garage по тем же правилам, что при сборе, поэтому
 * сайты источников не запрашиваются. Статьи без картинки при повторном запуске проверяются заново.
 */
@Service
public class ImageBackfill {
    private static final Logger log = LoggerFactory.getLogger(ImageBackfill.class);

    private final NewsPageRepository pages;
    private final NewsSourceRepository sources;
    private final RawPageStorage rawPages;
    private final List<AbstractNewsParser> parsers;

    public ImageBackfill(NewsPageRepository pages, NewsSourceRepository sources, RawPageStorage rawPages,
                         List<AbstractNewsParser> parsers) {
        this.pages = pages;
        this.sources = sources;
        this.rawPages = rawPages;
        this.parsers = parsers;
    }

    public Result run() {
        Map<Long, NewsSource> byId = sources.findAll().stream()
                .collect(Collectors.toMap(NewsSource::getId, Function.identity()));
        int checked = 0;
        int found = 0;
        int failed = 0;
        long lastId = 0;
        for (List<NewsPage> batch = next(lastId); !batch.isEmpty(); batch = next(lastId)) {
            for (NewsPage page : batch) {
                lastId = page.getId();
                checked++;
                // у ленивой связи id источника есть и без загрузки самого источника
                NewsSource source = byId.get(page.getSource().getId());
                AbstractNewsParser parser = source == null ? null : parsers.stream()
                        .filter(candidate -> candidate.supports(source)).findFirst().orElse(null);
                if (parser == null) continue;
                try {
                    String image = parser.imageFromSaved(rawPages.load(page.getRawKey()), page.getUrl());
                    if (image != null) {
                        pages.setImageUrl(page.getId(), image);
                        found++;
                    }
                } catch (RuntimeException ex) {
                    failed++;
                    log.warn("Не удалось взять картинку статьи {}: {}", page.getId(), ex.toString());
                }
            }
        }
        log.info("Картинки по сохраненным копиям: проверено {}, найдено {}, ошибок {}", checked, found, failed);
        return new Result(checked, found, failed);
    }

    private List<NewsPage> next(long afterId) {
        return pages.findTop200ByImageUrlIsNullAndRawKeyIsNotNullAndIdGreaterThanOrderByIdAsc(afterId);
    }

    public record Result(int checked, int found, int failed) { }
}
