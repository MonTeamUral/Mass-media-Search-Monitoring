package collector.parser;

import collector.entity.NewsSource;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.springframework.stereotype.Component;
import collector.repository.NewsPageRepository;
import collector.pipeline.IndexingQueue;
import collector.pipeline.RawPageStorage;

import java.net.URI;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.stream.Collectors;

/**
 * Города сети N1 (E1.RU, 74.RU, 72.RU, 59.RU, UFA1.RU и другие): верстка у всех одна. Сайт сети узнается
 * по адресу ленты /text/, поэтому новый город добавляется только строкой в sources.
 * Источник https://74.ru/text/ – все новости сайта, https://74.ru/text/economics/ – только одна рубрика:
 * берутся статьи, адрес которых начинается с адреса источника.
 */
@Component
public class N1NewsParser extends AbstractNewsParser {
    private static final String FEED = "/text/";
    // адрес статьи: /text/рубрика/год/месяц/день/номер/
    private static final String ARTICLE_PATH = "/text/[a-z_]+/\\d{4}/\\d{2}/\\d{2}/\\d+/?";

    public N1NewsParser(NewsPageRepository pageRepository, RawPageStorage rawPages, IndexingQueue indexingQueue) {
        super(pageRepository, rawPages, indexingQueue);
    }

    @Override
    public boolean supports(NewsSource source) {
        try {
            URI uri = URI.create(source.getUrl());
            return "html".equals(source.getKind()) && uri.getPath().startsWith(FEED);
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    @Override
    protected List<String> extractArticleLinks(Document listing, NewsSource source) {
        URI sourceUri = URI.create(source.getUrl());
        String host = sourceUri.getHost();
        LinkedHashSet<String> links = new LinkedHashSet<>();
        for (Element link : listing.select("a[href]")) {
            try {
                URI uri = URI.create(link.absUrl("href"));
                if (host.equalsIgnoreCase(uri.getHost()) && uri.getPath().startsWith(sourceUri.getPath())
                        && uri.getPath().matches(ARTICLE_PATH)) {
                    links.add(uri.getScheme() + "://" + uri.getAuthority() + uri.getPath());
                }
            } catch (IllegalArgumentException ignored) {
            }
        }
        return List.copyOf(links);
    }

    @Override
    protected String extractTitle(Document article) {
        String title = article.selectFirst("h1") == null ? "" : article.selectFirst("h1").text().trim();
        if (title.isBlank()) title = article.select("meta[property=og:title]").attr("content").trim();
        return title;
    }

    /** Фото статьи – первая картинка в ее тексте. В og:image у N1 карточка с заголовком поверх фото. */
    @Override
    protected String mainPhoto(Document article) {
        for (Element image : article.select("#articleBody img[src]")) {
            String url = photoOrNull(image.attr("abs:src"));
            if (url != null) return url;
        }
        return null;
    }

    @Override
    protected Element articleBody(Document article) {
        return article.getElementById("articleBody");
    }

    /**
     * Видео (Viqeo) и встроенные материалы N1 дорисовывает в браузере: в странице на их месте только
     * загрузчик и подпись. Они заменяются ссылкой на статью с подписью к ним.
     */
    @Override
    protected void prepareBody(Element body, String url) {
        for (Element block : body.select("[class*=articleBlockViqeo], [class*=articleBlockEmbed]")) {
            boolean video = block.className().contains("articleBlockViqeo");
            Element figure = new Element("figure");
            figure.appendElement("p").appendElement("a").attr("href", url)
                    .text(video ? "Видео – смотреть в статье на сайте источника"
                            : "Встроенный материал – смотреть в статье на сайте источника");
            String caption = block.select("[data-image-caption]").text();
            if (!caption.isBlank()) figure.appendElement("figcaption").text(caption);
            block.replaceWith(figure);
        }
    }

    @Override
    protected String extractText(Document article) {
        var blocks = article.select("#articleBody [data-article-block-text]");
        if (blocks.isEmpty()) blocks = article.select("#articleBody div[class*='uiArticleBlockText_']");
        return blocks.stream()
                .map(Element::text)
                .map(String::trim)
                .filter(value -> !value.isBlank())
                .collect(Collectors.joining("\n\n"));
    }
}
