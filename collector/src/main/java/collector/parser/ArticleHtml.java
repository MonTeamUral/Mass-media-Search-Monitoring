package collector.parser;

import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.jsoup.nodes.Node;
import org.jsoup.nodes.TextNode;
import org.jsoup.safety.Safelist;

import java.net.URI;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Тело статьи с разметкой для показа в кабинете (news.content_html): абзацы, заголовки, списки, ссылки,
 * выделение, цитаты, таблицы, картинки с подписями и видео. Скрипты, стили, классы, реклама и формы
 * убираются, адреса становятся абсолютными. Кабинет перед показом чистит разметку еще раз.
 * Текст для модели (news.content) остается отдельно, без разметки.
 */
public final class ArticleHtml {
    // короче этого тело не сохраняется: значит, разметку найти не удалось
    private static final int MIN_TEXT = 100;
    // видео с этих сервисов встраивается; остальные iframe (реклама, опросы, счетчики) убираются
    private static final Set<String> VIDEO_HOSTS = Set.of(
            "youtube.com", "youtube-nocookie.com", "rutube.ru", "vk.com", "vkvideo.ru", "ok.ru", "dzen.ru",
            "player.vimeo.com");
    private static final Pattern LAZY_IMAGE = Pattern.compile("^(data:|about:)", Pattern.CASE_INSENSITIVE);
    // строки-пометки рекламы посреди текста (URA.RU: «Продолжение после рекламы») и хвосты анонсов
    private static final Pattern AD_LABEL = Pattern.compile(
            "^(продолжение после рекламы|реклама|читать далее|читать дальше|читать полностью)[.…]*$",
            Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    // маркировка рекламы по закону: «Реклама. ООО "…". ИНН …», «erid: 2Vtzqx…»
    private static final Pattern AD_MARKING = Pattern.compile(
            "^(реклама[.:]?\\s.*(инн|огрн|erid|рекламодатель)|erid\\s*:?\\s*\\S+$)",
            Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    // «Читайте также на РИА Новости Крым:» – за ним идут заголовки других статей
    private static final Pattern RELATED_LABEL = Pattern.compile(
            "^(читайте|читать) (также|еще|ещё)( на [^:]{1,60})?:?$", Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    // заголовок другой статьи: короткая строка без точки в конце
    private static final int HEADLINE_MAX = 200;
    private static final Pattern SENTENCE_END = Pattern.compile("[.!?…:;]$");
    // призывы подписаться на каналы издания – только в конце статьи: «сообщил в телеграм-канале» в конце
    // обычной новости сюда не подходит
    private static final Pattern PROMO = Pattern.compile(
            "(подписывайтесь|подпишитесь|подпишись|в нашем телеграм|в нашем канале|в наших каналах|из наших каналов"
                    + "|в наших соцсетях|в наших социальных сетях|следите за нами|присоединяйтесь к нам)",
            Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    private static final int PROMO_MAX = 400;
    // блок с картинкой или видео без подписи: для правил абзацев он не пустой
    private static final String MEDIA = "img, video, audio, iframe";
    private static final String MEDIA_BLOCK = "[медиа]";
    // теги шаблонов DLE, которые 46ТВ оставляет в тексте ленты: {short-story limit="5000"}
    private static final Pattern TEMPLATE_TAG = Pattern.compile("\\{/?(short|full)-story[^}]*}");
    // блочные элементы: div, в котором они есть, – обертка, а div только с текстом – абзац
    private static final Set<String> BLOCKS = Set.of("p", "div", "figure", "figcaption", "ul", "ol", "li", "dl", "dt",
            "dd", "blockquote", "pre", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "h1", "h2", "h3", "h4",
            "h5", "h6", "hr", "video", "audio", "iframe");
    // в этих элементах пробелы между дочерними элементами ничего не значат (отступы исходной верстки)
    private static final Set<String> CONTAINERS = Set.of("body", "figure", "ul", "ol", "dl", "table", "thead", "tbody",
            "tfoot", "tr", "blockquote");
    private static final Safelist SAFE = Safelist.relaxed()
            .addTags("figure", "figcaption", "video", "audio", "source", "iframe", "hr", "s")
            .addAttributes("video", "src", "poster", "controls", "width", "height")
            .addAttributes("audio", "src", "controls")
            .addAttributes("source", "src", "type")
            .addAttributes("iframe", "src", "width", "height", "allowfullscreen", "allow")
            .addProtocols("video", "src", "http", "https")
            .addProtocols("video", "poster", "http", "https")
            .addProtocols("audio", "src", "http", "https")
            .addProtocols("source", "src", "http", "https")
            .addProtocols("iframe", "src", "https");

    private ArticleHtml() { }

    /**
     * Чистая разметка тела статьи или null, если в нем почти нет текста.
     *
     * @param body    элемент страницы с телом статьи, сама страница не меняется
     * @param baseUri адрес статьи: по нему относительные ссылки и картинки становятся абсолютными
     */
    public static String clean(Element body, String baseUri) {
        if (body == null) return null;
        // копия узлов, а не body.html(): у страницы включен pretty print, и в разметку попали бы отступы
        Document copy = Document.createShell(baseUri);
        copy.outputSettings().prettyPrint(false);
        for (Node child : body.childNodesCopy()) copy.body().appendChild(child);
        copy.select("script, style, template, noscript, svg, button, form, input, select, textarea, "
                + "[data-creative], [hidden], [aria-hidden=true]").remove();
        // заглушка вместо фото (URA.RU помечает ее в alt словом «заглушка»)
        copy.select("img[alt~=(?iu)заглушк]").remove();
        restoreLazyImages(copy);

        Document.OutputSettings output = new Document.OutputSettings().prettyPrint(false);
        Document clean = Jsoup.parseBodyFragment(Jsoup.clean(copy.body().html(), baseUri, SAFE, output), baseUri);
        clean.outputSettings(output);
        clean.select("iframe").forEach(frame -> {
            if (!isVideo(frame.attr("src"))) frame.remove();
        });
        // картинка, у которой адрес был data: или относительный без адреса статьи, осталась без src
        clean.select("img:not([src]), video:not([src]):not(:has(source))").remove();
        // span без классов ничего не значит: остается его содержимое
        clean.select("span").unwrap();
        removeEmpty(clean.body());
        simplifyDivs(clean.body());
        dropIndentation(clean.body());
        collapseSpaces(clean.body());
        clean.select("p").forEach(paragraph -> {
            if (AD_LABEL.matcher(paragraph.text().trim()).matches()) paragraph.remove();
        });
        // те же правила, что для текста статьи: блоки верхнего уровня – как абзацы
        // картинка или видео без подписи – тоже содержание: такой блок не считается пустым
        List<Element> blocks = new ArrayList<>(clean.body().children());
        List<String> texts = blocks.stream()
                .map(block -> block.text().isBlank() && !block.select(MEDIA).isEmpty() ? MEDIA_BLOCK : block.text())
                .toList();
        for (int index : clutter(texts)) blocks.get(index).remove();
        allTextNodes(clean.body()).forEach(node -> node.text(TEMPLATE_TAG.matcher(node.getWholeText()).replaceAll("")));
        String html = clean.body().html().trim();
        return clean.body().text().length() < MIN_TEXT ? null : html;
    }

    /** Разметка для текста без нее (полный текст из ленты): абзацы через пустую строку становятся p. */
    public static String fromText(String text) {
        if (text == null || text.length() < MIN_TEXT) return null;
        Document document = Document.createShell("");
        document.outputSettings().prettyPrint(false);
        for (String paragraph : withoutClutter(List.of(text.split("\n\\s*\n")))) {
            if (!paragraph.isBlank()) document.body().appendElement("p").text(paragraph.trim());
        }
        return document.body().html();
    }

    /**
     * Абзацы без лишнего: рекламной маркировки, «Читайте также» с заголовками других статей и призывов
     * подписаться на каналы издания в конце статьи. Теги шаблонов убираются из текста.
     */
    public static List<String> withoutClutter(List<String> paragraphs) {
        List<String> texts = paragraphs.stream().map(paragraph -> TEMPLATE_TAG.matcher(paragraph).replaceAll("").trim())
                .toList();
        Set<Integer> drop = clutter(texts);
        List<String> kept = new ArrayList<>();
        for (int i = 0; i < texts.size(); i++) {
            if (!drop.contains(i) && !texts.get(i).isEmpty()) kept.add(texts.get(i));
        }
        return kept;
    }

    /** Номера лишних абзацев (правила – у withoutClutter). */
    static Set<Integer> clutter(List<String> paragraphs) {
        List<String> texts = paragraphs.stream().map(String::trim).toList();
        Set<Integer> drop = new HashSet<>();
        for (int i = 0; i < texts.size(); i++) {
            if (AD_MARKING.matcher(texts.get(i)).find()) {
                drop.add(i);
            } else if (RELATED_LABEL.matcher(texts.get(i)).matches()) {
                drop.add(i);
                // заголовки после «Читайте также»; первый абзац с точкой в конце – снова текст статьи
                while (i + 1 < texts.size() && isHeadline(texts.get(i + 1))) drop.add(++i);
            }
        }
        for (int i = texts.size() - 1; i >= 0; i--) {
            if (drop.contains(i)) continue;
            String text = texts.get(i);
            if (!text.isEmpty() && (text.length() > PROMO_MAX || !PROMO.matcher(text).find())) break;
            drop.add(i);
        }
        return drop;
    }

    private static boolean isHeadline(String text) {
        return !text.isEmpty() && text.length() <= HEADLINE_MAX && !SENTENCE_END.matcher(text).find();
    }

    /** У лениво загружаемых картинок настоящий адрес в data-src или srcset, а в src заглушка. */
    private static void restoreLazyImages(Document page) {
        for (Element image : page.select("img")) {
            String src = image.attr("src");
            if (!src.isBlank() && !LAZY_IMAGE.matcher(src).find()) continue;
            String lazy = image.hasAttr("data-src") ? image.attr("data-src") : firstSrcset(image.attr("srcset"));
            if (lazy.isBlank() && image.parent() != null && image.parent().tagName().equals("picture")) {
                Element source = image.parent().selectFirst("source[srcset]");
                if (source != null) lazy = firstSrcset(source.attr("srcset"));
            }
            if (lazy.isBlank()) image.remove();
            else image.attr("src", lazy);
        }
        // варианты картинки для разных экранов не нужны: адрес уже в img
        page.select("picture source").remove();
    }

    private static String firstSrcset(String srcset) {
        return srcset.isBlank() ? "" : srcset.split(",")[0].trim().split("\\s+")[0];
    }

    private static boolean isVideo(String src) {
        try {
            String host = URI.create(src).getHost();
            if (host == null) return false;
            String bare = host.startsWith("www.") ? host.substring(4) : host;
            return VIDEO_HOSTS.contains(bare);
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    /**
     * div с блоками внутри – обертка верстки, от нее остается содержимое; div только с текстом и строчными
     * элементами – абзац (так верстают Прайм и N1). Снизу вверх, чтобы внутренние обертки разбирались первыми.
     */
    private static void simplifyDivs(Element root) {
        List<Element> divs = new ArrayList<>(root.select("div"));
        Collections.reverse(divs);
        for (Element div : divs) {
            boolean hasBlocks = div.children().stream().anyMatch(child -> BLOCKS.contains(child.tagName()));
            if (hasBlocks) div.unwrap();
            else div.tagName("p");
        }
    }

    private static void dropIndentation(Element root) {
        for (Element element : root.getAllElements()) {
            if (!CONTAINERS.contains(element.tagName())) continue;
            for (Node child : new ArrayList<>(element.childNodes())) {
                if (child instanceof TextNode text && text.isBlank()) child.remove();
            }
        }
    }

    /** Отступы исходной верстки внутри текста: пробелы подряд схлопываются, по краям блоков убираются. */
    private static void collapseSpaces(Element root) {
        for (TextNode text : allTextNodes(root)) {
            if (text.parent() instanceof Element parent && !parent.tagName().equals("pre")) {
                String value = text.getWholeText().replaceAll("\\s+", " ");
                if (BLOCKS.contains(parent.tagName())) {
                    if (text.siblingIndex() == 0) value = value.stripLeading();
                    if (text.siblingIndex() == parent.childNodeSize() - 1) value = value.stripTrailing();
                }
                text.text(value);
            }
        }
    }

    private static List<TextNode> allTextNodes(Element root) {
        List<TextNode> nodes = new ArrayList<>();
        for (Element element : root.getAllElements()) nodes.addAll(element.textNodes());
        return nodes;
    }

    /** Элементы без текста и без медиа (пустые обертки, места под рекламу) убираются снизу вверх. */
    private static void removeEmpty(Element root) {
        List<Element> elements = new ArrayList<>(root.getAllElements());
        elements.remove(0);
        Collections.reverse(elements);
        for (Element element : elements) {
            if (element.parent() == null) continue;
            String tag = element.tagName();
            boolean media = Set.of("img", "video", "audio", "iframe", "source", "br", "hr").contains(tag)
                    || !element.select("img, video, audio, iframe").isEmpty();
            if (!media && element.text().isBlank()) element.remove();
        }
    }
}
