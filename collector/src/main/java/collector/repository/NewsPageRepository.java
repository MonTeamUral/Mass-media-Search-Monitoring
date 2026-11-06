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

    /** Статьи с сохраненной копией и без картинки, по порядку id: для досбора картинок. */
    List<NewsPage> findTop200ByImageUrlIsNullAndRawKeyIsNotNullAndIdGreaterThanOrderByIdAsc(Long id);

    /** Только картинка: остальные колонки строки в это время может менять ai-worker. */
    @Modifying
    @Transactional
    @Query("update NewsPage p set p.imageUrl = :imageUrl where p.id = :id")
    int setImageUrl(@Param("id") Long id, @Param("imageUrl") String imageUrl);
}
