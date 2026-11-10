package collector.parser;

import org.jsoup.Jsoup;
import org.jsoup.nodes.Element;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ArticleHtmlTest {
    private static final String URL = "https://news.test/text/2026/11/06/1/";
    private static final String LONG = "Достаточно длинный абзац, чтобы тело статьи не сочли пустым. "
            + "В нем больше ста символов, как в настоящей статье.";

    private static Element body(String html) {
        return Jsoup.parse("<html><body><div id=\"body\">" + html + "</div></body></html>", URL).getElementById("body");
    }

    @Test
    void markupStaysScriptsStylesAndClassesGo() {
        String html = ArticleHtml.clean(body("""
                <div class="block_x" style="color:red"><p>%s <b>жирный</b> и <a href="/text/2/" onclick="x()">ссылка</a></p></div>
                <h2 class="h">Подзаголовок</h2>
                <ul><li>первый</li><li>второй</li></ul>
                <blockquote><p>Цитата</p></blockquote>
                <table><tr><td>ячейка</td></tr></table>
                <script>alert(1)</script><style>p{}</style>
                """.formatted(LONG)), URL);

        assertTrue(html.contains("<b>жирный</b>"));
        assertTrue(html.contains("<a href=\"https://news.test/text/2/\">ссылка</a>"));
        assertTrue(html.contains("<h2>Подзаголовок</h2>"));
        assertTrue(html.contains("<ul><li>первый</li><li>второй</li></ul>"));
        assertTrue(html.contains("<blockquote><p>Цитата</p></blockquote>"));
        assertTrue(html.contains("<td>ячейка</td>"));
        assertFalse(html.contains("script") || html.contains("style") || html.contains("class") || html.contains("onclick"));
    }

    @Test
    void imagesGetAbsoluteAndLazyOnesRealAddresses() {
        String html = ArticleHtml.clean(body("""
                <p>%s</p>
                <figure><img src="/photo/1.jpg" alt="Фото"><figcaption>Подпись</figcaption></figure>
                <img src="data:image/gif;base64,R0lGOD" data-src="https://cdn.test/2.jpg">
                <picture><source srcset="https://cdn.test/3.webp 1x, https://cdn.test/3@2x.webp 2x"><img src=""></picture>
                <img src="data:image/svg+xml,%%3csvg%%3e">
                """.formatted(LONG)), URL);

        assertTrue(html.contains("<figure><img src=\"https://news.test/photo/1.jpg\" alt=\"Фото\"><figcaption>Подпись</figcaption></figure>"));
        assertTrue(html.contains("src=\"https://cdn.test/2.jpg\""));
        assertTrue(html.contains("src=\"https://cdn.test/3.webp\""));
        assertFalse(html.contains("data:"));
    }

    @Test
    void videoFromKnownServicesStaysOtherIframesGo() {
        String html = ArticleHtml.clean(body("""
                <p>%s</p>
                <iframe src="https://vk.com/video_ext.php?oid=-1&amp;id=2" allowfullscreen></iframe>
                <iframe src="https://www.youtube.com/embed/abc"></iframe>
                <iframe src="https://ads.test/banner"></iframe>
                <video src="https://cdn.test/clip.mp4" controls></video>
                """.formatted(LONG)), URL);

        assertTrue(html.contains("src=\"https://vk.com/video_ext.php?oid=-1&amp;id=2\""));
        assertTrue(html.contains("src=\"https://www.youtube.com/embed/abc\""));
        assertTrue(html.contains("<video src=\"https://cdn.test/clip.mp4\""));
        assertFalse(html.contains("ads.test"));
    }

    @Test
    void adPlaceholdersAndEmptyWrappersGo() {
        String html = ArticleHtml.clean(body("""
                <div><p>%s</p></div>
                <div data-creative="inread"><div><span></span></div></div>
                <p>Продолжение после рекламы</p>
                <div class="slot"><div> </div></div>
                """.formatted(LONG)), URL);

        // обертка без смысла снимается, остается абзац
        assertEquals("<p>" + LONG + "</p>", html);
    }

    @Test
    void divWithTextBecomesParagraph() {
        String html = ArticleHtml.clean(body("""
                <div class="article__block"><div class="article__text"><strong>МОСКВА, 6 ноя – ПРАЙМ.</strong> %s</div></div>
                <div><div><figure><div><img src="https://cdn.test/1.jpg"></div><figcaption>Подпись</figcaption></figure></div></div>
                """.formatted(LONG)), URL);

        assertEquals("<p><strong>МОСКВА, 6 ноя – ПРАЙМ.</strong> " + LONG + "</p>"
                + "<figure><p><img src=\"https://cdn.test/1.jpg\"></p><figcaption>Подпись</figcaption></figure>", html);
    }

    @Test
    void almostNoTextMeansNoBody() {
        assertNull(ArticleHtml.clean(body("<p>Коротко</p><img src=\"https://cdn.test/1.jpg\">"), URL));
        assertNull(ArticleHtml.clean(null, URL));
    }

    @Test
    void textBecomesParagraphs() {
        String html = ArticleHtml.fromText(LONG + "\n\nВторой абзац: 2 < 3 & «кавычки».");

        assertEquals("<p>" + LONG + "</p><p>Второй абзац: 2 &lt; 3 &amp; «кавычки».</p>", html);
        assertNull(ArticleHtml.fromText("Коротко"));
    }

    @Test
    void adMarkingRelatedHeadlinesAndPromoTailGo() {
        // так заканчиваются статьи РИА Новости Крым, посреди текста – маркировка рекламы
        List<String> paragraphs = List.of(
                "Первый абзац о погоде в Крыму.",
                "Реклама. ООО \"Институт Движения\". ИНН 1101156870",
                "Второй абзац: синоптики ждут снег.",
                "erid: 2VfnxwuJ9Xs",
                "Самые важные новости ищите в наших соцсетях: Telegram, Дзен, ВКонтакте и МАКС.",
                "Читайте также на РИА Новости Крым:",
                "Взрывы гремели ночью на Украине",
                "Границы Украины могут измениться: что имел в виду Трамп");

        assertEquals(List.of("Первый абзац о погоде в Крыму.", "Второй абзац: синоптики ждут снег."),
                ArticleHtml.withoutClutter(paragraphs));
    }

    @Test
    void articleTextAfterRelatedLinksAndChannelSourceStay() {
        List<String> paragraphs = List.of(
                "Читайте также:",
                "Цены на бензин выросли",
                "Губернатор пообещал разобраться с ценами.",
                "Об этом он сообщил в своем телеграм-канале.");

        assertEquals(List.of("Губернатор пообещал разобраться с ценами.", "Об этом он сообщил в своем телеграм-канале."),
                ArticleHtml.withoutClutter(paragraphs));
    }

    @Test
    void sameRulesForMarkupAndPhotoAtTheEndStays() {
        String html = ArticleHtml.clean(body("<p>" + LONG + "</p><figure><img src=\"/1.jpg\"></figure>"
                + "<p>Всё самое интересное публикуем в телеграм-канале 116.RU. Подписывайтесь!</p>"
                + "<p><strong>Читайте также:</strong></p><p><a href=\"/2\">Другая новость</a></p>"), URL);

        assertEquals("<p>" + LONG + "</p><figure><img src=\"https://news.test/1.jpg\"></figure>", html);
    }

    @Test
    void templateTagsLeaveFeedText() {
        String html = ArticleHtml.fromText("{short-story limit=\"5000\"} " + LONG);

        assertEquals("<p>" + LONG + "</p>", html);
    }
}
