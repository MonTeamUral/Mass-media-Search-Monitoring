package collector.repository;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.transaction.annotation.Transactional;
import collector.entity.NewsPage;

import java.util.List;

public interface NewsPageRepository extends JpaRepository<NewsPage, Long> {
    boolean existsByUrl(String url);

    /** E1.RU и 74.RU публикуют одни и те же статьи под разными адресами. */
    boolean existsByTitle(String title);

    /** Статьи с сохраненной копией и без тела с разметкой, по порядку id: для досбора. */
    List<NewsPage> findTop200ByContentHtmlIsNullAndRawKeyIsNotNullAndIdGreaterThanOrderByIdAsc(Long id);

    /**
     * Тело с разметкой и картинка, если ее еще нет. Только эти колонки: остальные в это время может менять
     * ai-worker.
     */
    @Modifying
    @Transactional
    @Query("update NewsPage p set p.contentHtml = :html, p.imageUrl = coalesce(p.imageUrl, :imageUrl) where p.id = :id")
    int fillFromSaved(@Param("id") Long id, @Param("imageUrl") String imageUrl, @Param("html") String html);
}
