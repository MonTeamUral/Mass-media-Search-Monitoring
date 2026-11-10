package collector.repository;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.transaction.annotation.Transactional;
import collector.entity.NewsPage;

import java.time.OffsetDateTime;
import java.util.List;

public interface NewsPageRepository extends JpaRepository<NewsPage, Long> {
    boolean existsByUrl(String url);

    /** E1.RU и 74.RU публикуют одни и те же статьи под разными адресами. */
    boolean existsByTitle(String title);

    /** Статьи с сохраненной копией и без тела с разметкой, по порядку id: для досбора. */
    List<NewsPage> findTop200ByContentHtmlIsNullAndRawKeyIsNotNullAndIdGreaterThanOrderByIdAsc(Long id);

    /**
     * Тело с разметкой, картинка, если ее еще нет, и текст по нынешним правилам, если он не короче половины
     * прежнего. Только эти колонки: остальные в это время может менять ai-worker.
     */
    @Modifying
    @Transactional
    @Query(value = """
            UPDATE news SET content_html = :html, image_url = coalesce(image_url, :imageUrl),
                   content = CASE WHEN CAST(:text AS text) IS NOT NULL
                                   AND length(CAST(:text AS text)) * 2 >= length(content)
                                  THEN CAST(:text AS text) ELSE content END
            WHERE id = :id""", nativeQuery = true)
    int fillFromSaved(@Param("id") Long id, @Param("imageUrl") String imageUrl, @Param("html") String html,
                      @Param("text") String text);

    /**
     * Свежие статьи источника, которые пора перечитать: короткие или с пометкой, что статья дописывается,
     * собранные после since, давно не перечитанные (retryBefore) и перечитанные меньше maxRefreshes раз.
     */
    @Query("""
            select p from NewsPage p
            where p.source.id = :sourceId and p.collectedAt > :since and p.refreshCount < :maxRefreshes
              and (p.refreshedAt is null or p.refreshedAt < :retryBefore)
              and (length(p.content) < :shortText or p.content like '%Материал дополняется'
                   or p.content like '%Читать далее')
            order by p.id desc""")
    List<NewsPage> findToRefresh(@Param("sourceId") Long sourceId, @Param("since") OffsetDateTime since,
                                 @Param("retryBefore") OffsetDateTime retryBefore,
                                 @Param("maxRefreshes") int maxRefreshes, @Param("shortText") int shortText,
                                 Pageable limit);

    /**
     * Статья дописана на сайте: новый текст, разметка, картинка и копия страницы, статус new – ai-worker
     * пересчитает выжимку, отрасли, приоритет и вектор.
     */
    @Modifying
    @Transactional
    @Query(value = """
            UPDATE news SET content = :content, content_html = :html, image_url = coalesce(:imageUrl, image_url),
                   raw_key = coalesce(:rawKey, raw_key), status = 'new', attempts = 0, last_error = NULL,
                   refreshed_at = now(), refresh_count = refresh_count + 1
            WHERE id = :id""", nativeQuery = true)
    int refresh(@Param("id") Long id, @Param("content") String content, @Param("html") String html,
                @Param("imageUrl") String imageUrl, @Param("rawKey") String rawKey);

    /** Статья перечитана, но не выросла: следующая попытка не раньше чем через интервал. */
    @Modifying
    @Transactional
    @Query(value = "UPDATE news SET refreshed_at = now(), refresh_count = refresh_count + 1 WHERE id = :id",
            nativeQuery = true)
    int markRefreshed(@Param("id") Long id);
}
