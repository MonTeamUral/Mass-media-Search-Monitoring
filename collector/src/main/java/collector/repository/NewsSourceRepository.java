package collector.repository;

import collector.entity.NewsSource;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

public interface NewsSourceRepository extends JpaRepository<NewsSource, Long> {
    List<NewsSource> findAllByEnabledTrueOrderByIdAsc();

    /** Время последнего обхода показывается в разделе «Источники». */
    @Transactional
    @Modifying
    @Query(value = "UPDATE sources SET last_polled_at = now() WHERE id = :id", nativeQuery = true)
    void markPolled(Long id);
}
