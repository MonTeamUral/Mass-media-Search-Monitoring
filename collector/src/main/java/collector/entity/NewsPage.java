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

    /** Ключ исходной страницы в S3 (Garage) или null, если сохранить не вышло. */
    @Column(name = "raw_key", columnDefinition = "text")
    private String rawKey;

    /** Адрес картинки статьи на сайте источника или null. Сама картинка не скачивается. */
    @Column(name = "image_url", columnDefinition = "text")
    private String imageUrl;

    /** Тело статьи с разметкой для кабинета (ArticleHtml) или null. */
    @Column(name = "content_html", columnDefinition = "text")
    private String contentHtml;

    // Заполняет база: время сбора и когда и сколько раз статью перечитывали (AbstractNewsParser.refreshShort)
    @Column(name = "collected_at", insertable = false, updatable = false)
    private OffsetDateTime collectedAt;

    @Column(name = "refreshed_at", insertable = false, updatable = false)
    private OffsetDateTime refreshedAt;

    @Column(name = "refresh_count", insertable = false, updatable = false)
    private int refreshCount;

    protected NewsPage() { }

    public NewsPage(String title, String content, NewsSource source, String url, OffsetDateTime publishedAt,
                    String rawKey, String imageUrl, String contentHtml) {
        this.title = title;
        this.content = content;
        this.source = source;
        this.url = url;
        this.publishedAt = publishedAt;
        this.rawKey = rawKey;
        this.imageUrl = imageUrl;
        this.contentHtml = contentHtml;
    }

    public Long getId() { return id; }
    public String getTitle() { return title; }
    public String getContent() { return content; }
    public NewsSource getSource() { return source; }
    public String getUrl() { return url; }
    public OffsetDateTime getPublishedAt() { return publishedAt; }
    public String getRawKey() { return rawKey; }
    public String getImageUrl() { return imageUrl; }
    public String getContentHtml() { return contentHtml; }
}
