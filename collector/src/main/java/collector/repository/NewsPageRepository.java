package collector.repository;

import org.springframework.data.jpa.repository.JpaRepository;
import collector.entity.NewsPage;

public interface NewsPageRepository extends JpaRepository<NewsPage, Long> {
    boolean existsByUrl(String url);

    /** E1.RU и 74.RU публикуют одни и те же статьи под разными адресами. */
    boolean existsByTitle(String title);
}
