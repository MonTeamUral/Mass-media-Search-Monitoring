package collector.entity;

import jakarta.persistence.*;

import java.time.OffsetDateTime;

/**
 * Статья в общей таблице news. Collector заполняет только сырые поля,
 * остальные (статус, выжимка, отрасли, эмбеддинг) получают значения по умолчанию и дописываются ai-worker.
 */
@Entity
@Table(name = "news")
public class NewsPage {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "source_id", nullable = false)
    private NewsSource source;

    @Column(nullable = false, unique = true, columnDefinition = "text")
    private String url;

    @Column(nullable = false, columnDefinition = "text")
    private String title;

    @Column(nullable = false, columnDefinition = "text")
    private String content;

    @Column(name = "published_at", nullable = false)
    private OffsetDateTime publishedAt;

    protected NewsPage() { }

    public NewsPage(String title, String content, NewsSource source, String url, OffsetDateTime publishedAt) {
        this.title = title;
        this.content = content;
        this.source = source;
        this.url = url;
        this.publishedAt = publishedAt;
    }

    public Long getId() { return id; }
    public String getTitle() { return title; }
    public String getContent() { return content; }
    public NewsSource getSource() { return source; }
    public String getUrl() { return url; }
    public OffsetDateTime getPublishedAt() { return publishedAt; }
}
