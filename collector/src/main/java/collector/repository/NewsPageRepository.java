package collector.repository;

import org.springframework.data.jpa.repository.JpaRepository;
import collector.entity.NewsPage;

public interface NewsPageRepository extends JpaRepository<NewsPage, Long> {
    boolean existsByUrl(String url);
}
