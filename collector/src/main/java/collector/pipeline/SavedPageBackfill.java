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
 * Тело с разметкой и картинка для статей, собранных до того, как collector стал их запоминать
 * (POST /api/collector/backfill). Берутся из сохраненной копии статьи в Garage по тем же правилам, что при сборе,
 * поэтому сайты источников не запрашиваются. Картинка, которая уже есть, не меняется.
 * Статьи, у которых тело найти не удалось, при повторном запуске проверяются заново.
 */
@Service
public class SavedPageBackfill {
    private static final Logger log = LoggerFactory.getLogger(SavedPageBackfill.class);

    private final NewsPageRepository pages;
    private final NewsSourceRepository sources;
    private final RawPageStorage rawPages;
    private final List<AbstractNewsParser> parsers;

    public SavedPageBackfill(NewsPageRepository pages, NewsSourceRepository sources, RawPageStorage rawPages,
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
        int withHtml = 0;
        int withImage = 0;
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
                    AbstractNewsParser.Saved saved = parser.fromSaved(rawPages.load(page.getRawKey()), page.getUrl());
                    if (saved.html() == null && saved.imageUrl() == null && saved.text() == null) continue;
                    // текст тоже по нынешним правилам; короче половины прежнего не берется: у части лент
                    // полный текст пришел из самой ленты, а на странице его меньше
                    pages.fillFromSaved(page.getId(), saved.imageUrl(), saved.html(), saved.text());
                    if (saved.html() != null) withHtml++;
                    if (saved.imageUrl() != null) withImage++;
                } catch (RuntimeException ex) {
                    failed++;
                    log.warn("Не удалось разобрать сохраненную копию статьи {}: {}", page.getId(), ex.toString());
                }
            }
        }
        log.info("Досбор по сохраненным копиям: проверено {}, с разметкой {}, с картинкой {}, ошибок {}",
                checked, withHtml, withImage, failed);
        return new Result(checked, withHtml, withImage, failed);
    }

    private List<NewsPage> next(long afterId) {
        return pages.findTop200ByContentHtmlIsNullAndRawKeyIsNotNullAndIdGreaterThanOrderByIdAsc(afterId);
    }

    public record Result(int checked, int withHtml, int withImage, int failed) { }
}
