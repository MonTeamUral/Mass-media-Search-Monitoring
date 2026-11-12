import { Document, Font, Image, Link, Page, Path, StyleSheet, Svg, Text, View, pdf } from '@react-pdf/renderer';
import latoRegular from 'lato-font/fonts/lato-normal/lato-normal.woff?url';
import latoSemibold from 'lato-font/fonts/lato-semibold/lato-semibold.woff?url';
import latoBold from 'lato-font/fonts/lato-bold/lato-bold.woff?url';
import logoMark from '../assets/logo-mark.png';
import { ICON_PATHS } from '../components/Icon.jsx';
import { PRIORITY_LABELS, TYPE_LABELS } from '../data.js';
import { scoreBand } from '../live.jsx';

Font.register({
  family: 'Lato',
  fonts: [
    { src: latoRegular, fontWeight: 400 },
    { src: latoSemibold, fontWeight: 600 },
    { src: latoBold, fontWeight: 700 },
  ],
});
// слова по слогам не переносим
Font.registerHyphenationCallback((word) => [word]);

// Лист A4 в пунктах: высота, поля сверху и снизу, место под нижнюю строку с номером страницы
const PAGE = { height: 841.89, top: 36, bottom: 26, footer: 36 };
const PRIORITY_COLORS = { high: 'red', medium: 'orange', low: 'green' };

// Цвета берём из переменных styles.css, чтобы файл совпадал с экраном
function readColors() {
  const css = getComputedStyle(document.documentElement);
  const names = [
    'surface', 'border', 'text', 'text-soft', 'muted', 'accent', 'accent-bg', 'accent-bg-soft', 'tag-bg',
    'red', 'red-bg', 'orange', 'orange-bg', 'green', 'green-bg', 'purple', 'purple-bg',
  ];
  return Object.fromEntries(names.map((name) => [name, css.getPropertyValue(`--${name}`).trim()]));
}

// Размеры в пунктах
function createStyles(colors) {
  return StyleSheet.create({
    page: {
      paddingTop: PAGE.top, paddingBottom: PAGE.bottom, paddingHorizontal: 40,
      fontFamily: 'Lato', fontSize: 10.5, lineHeight: 1.45, color: colors.text, backgroundColor: colors.surface,
    },
    row: { flexDirection: 'row', alignItems: 'center' },
    grow: { flex: 1 },
    muted: { color: colors.muted },
    small: { fontSize: 9 },

    brand: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
    emblem: { width: 32, height: 32, marginRight: 10 },
    brandName: { fontSize: 13, fontWeight: 700, lineHeight: 1.2 },
    updated: { fontSize: 9, color: colors.muted, textAlign: 'right' },

    titleBlock: { marginTop: 16, paddingBottom: 12, marginBottom: 14, borderBottomWidth: 2, borderBottomColor: colors.accent },
    title: { fontSize: 24, fontWeight: 700, lineHeight: 1.2 },
    subtitle: { fontSize: 12, color: colors['text-soft'], marginTop: 4 },

    stats: { flexDirection: 'row', marginHorizontal: -5 },
    stat: { flex: 1, marginHorizontal: 5, padding: 10, borderWidth: 1, borderColor: colors.border, borderRadius: 8 },
    statHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: 4 },
    statValue: { fontSize: 20, fontWeight: 700, lineHeight: 1.2 },
    iconBox: { width: 26, height: 26, borderRadius: 7, alignItems: 'center', justifyContent: 'center' },
    iconBoxLeft: { marginRight: 10 },

    section: { fontSize: 15, fontWeight: 700, marginTop: 16, marginBottom: 8 },
    card: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, padding: 12, marginBottom: 8 },
    cardHead: { flexDirection: 'row', alignItems: 'flex-start' },
    cardTitle: { flex: 1, fontSize: 12, fontWeight: 700, lineHeight: 1.35, paddingRight: 12 },
    priority: { fontSize: 8.5, fontWeight: 600, paddingVertical: 3, paddingHorizontal: 8, borderRadius: 10 },
    meta: { fontSize: 9, color: colors.muted, marginTop: 4 },
    tags: { flexDirection: 'row', flexWrap: 'wrap', marginTop: 7, marginBottom: 2 },
    tag: {
      fontSize: 8.5, fontWeight: 600, color: colors.accent, backgroundColor: colors['tag-bg'],
      paddingVertical: 2, paddingHorizontal: 8, borderRadius: 10, marginRight: 5, marginBottom: 4,
    },
    summary: { color: colors['text-soft'] },
    why: { marginTop: 8, paddingVertical: 8, paddingHorizontal: 10, borderRadius: 6, backgroundColor: colors['accent-bg-soft'] },
    whyTitle: { fontSize: 10, fontWeight: 700, color: colors.accent, marginBottom: 2 },
    whyItem: { flexDirection: 'row', color: colors['text-soft'] },
    bullet: { width: 10, color: colors.accent },
    source: { fontSize: 9, color: colors.muted, marginTop: 8 },
    link: { color: colors.accent, textDecoration: 'none' },
    digestSection: { marginBottom: 8 },
    digestRefs: { color: colors.accent, fontWeight: 600 },
    digestNote: { marginTop: 2, marginBottom: 4 },
    digestArticle: { flexDirection: 'row', gap: 8, marginBottom: 6 },
    digestNumber: { width: 18, fontWeight: 700, color: colors.accent },
    empty: { padding: 14, borderWidth: 1, borderColor: colors.border, borderRadius: 8, color: colors.muted },

    trend: { flexDirection: 'row', alignItems: 'center' },
    trendTitle: { fontSize: 11, fontWeight: 700 },
    trendGrowth: { fontSize: 9, fontWeight: 600, color: colors.green, marginTop: 2 },

    // высота задана числом: по flexGrow библиотека отводит содержимому не весь лист
    content: { minHeight: PAGE.height - PAGE.top - PAGE.bottom - PAGE.footer },
    footer: {
      flexDirection: 'row', justifyContent: 'space-between', marginTop: 12, paddingTop: 8,
      borderTopWidth: 1, borderTopColor: colors.border, fontSize: 8.5, color: colors.muted,
    },
  });
}

function ReportIcon({ name, color }) {
  return (
    <Svg width={16} height={16} viewBox="0 0 24 24">
      <Path d={ICON_PATHS[name]} fill="none" stroke={color} strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" />
    </Svg>
  );
}

// color: пусто (синий), red, green или purple, как у значков на экране
function IconBox({ name, color, colors, style }) {
  const main = color ? colors[color] : colors.accent;
  const background = color ? colors[`${color}-bg`] : colors['accent-bg'];
  return (
    <View style={[style, { backgroundColor: background }]}>
      <ReportIcon name={name} color={main} />
    </View>
  );
}

function EventCard({ event, colors, styles }) {
  // приоритет для читателя сводки: балл 1–10 и полоса; у демо-событий только полоса
  const band = event.myScore ? scoreBand(event.myScore) : event.priority;
  const priorityColor = PRIORITY_COLORS[band];
  return (
    <View style={styles.card} wrap={false}>
      <View style={styles.cardHead}>
        <Text style={styles.cardTitle}>{event.title}</Text>
        {band && (
          <Text style={[styles.priority, { color: colors[priorityColor], backgroundColor: colors[`${priorityColor}-bg`] }]}>
            {event.myScore ? `для вас ${event.myScore}${event.score ? `, важность ${event.score}` : ''}` : PRIORITY_LABELS[band]}
          </Text>
        )}
      </View>
      <Text style={styles.meta}>{TYPE_LABELS[event.type]}. {event.source}, {event.date}, {event.time}</Text>
      <View style={styles.tags}>
        {event.topics.map((topic) => <Text style={styles.tag} key={topic}>{topic}</Text>)}
      </View>
      <Text style={styles.summary}>{event.summary}</Text>
      {event.why.length > 0 && (
        <View style={styles.why}>
          <Text style={styles.whyTitle}>Почему важно</Text>
          {event.why.map((reason) => (
            <View style={styles.whyItem} key={reason}>
              <Text style={styles.bullet}>•</Text>
              <Text style={styles.grow}>{reason}</Text>
            </View>
          ))}
        </View>
      )}
      <Text style={styles.source}>
        Первоисточник: <Link style={styles.link} src={event.url}>{event.link}</Link>
      </Text>
    </View>
  );
}

// Выводы ИИ за период и статьи, на которых они основаны: номера в выводах – номера статей в списке ниже
function DigestBlock({ digest, styles }) {
  if (!digest) return null;
  if (!digest.available) {
    return (
      <>
        <Text style={styles.section}>Выводы</Text>
        <Text style={styles.empty}>
          {digest.articles.length ? 'ИИ не смог составить выводы за этот период: ниже ключевые события.' : 'За этот период статей нет.'}
        </Text>
      </>
    );
  }
  return (
    <>
      <Text style={styles.section} minPresenceAhead={80}>Выводы</Text>
      {digest.sections.map((section) => (
        <View style={styles.digestSection} key={section.id} wrap={false}>
          <Text style={styles.whyTitle}>{section.title}</Text>
          {section.points.map((point) => (
            <View style={styles.whyItem} key={point.text}>
              <Text style={styles.bullet}>•</Text>
              <Text style={styles.grow}>
                {point.text}
                {point.refs.length > 0 && <Text style={styles.digestRefs}> [{point.refs.map((article) => article.n).join(', ')}]</Text>}
              </Text>
            </View>
          ))}
        </View>
      ))}
      <Text style={[styles.small, styles.muted, styles.digestNote]}>
        Выводы составил ИИ по выжимкам статей. Цифра у вывода – статья из списка ниже: проверьте первоисточник.
      </Text>
      <Text style={styles.section} minPresenceAhead={60}>Статьи, на которых основаны выводы</Text>
      {digest.articles.map((article) => (
        <View style={styles.digestArticle} key={article.n} wrap={false}>
          <Text style={styles.digestNumber}>{article.n}</Text>
          <View style={styles.grow}>
            <Link style={styles.link} src={article.url}>{article.title}</Link>
            <Text style={[styles.small, styles.muted]}>
              {article.source}, {new Date(article.published_at).toLocaleDateString('ru-RU')}
              {article.my_priority_score ? `, для вас ${article.my_priority_score} из 10` : ''}
              {article.priority_score ? `, важность ${article.priority_score}` : ''}
            </Text>
          </View>
        </View>
      ))}
    </>
  );
}

function ReportDocument({ report }) {
  const colors = readColors();
  const styles = createStyles(colors);

  // Рамка каждого листа: содержимое и строка внизу с номером страницы
  const pageLayout = ({ children, pageNumber, totalPages }) => (
    <>
      <View style={styles.content}>{children}</View>
      <View style={styles.footer}>
        <Text>{report.title}, {report.days}. Мониторинг СМИ и запросов</Text>
        <Text>Страница {pageNumber} из {totalPages}</Text>
      </View>
    </>
  );

  return (
    <Document title={`${report.title}, ${report.days}`} author="Мониторинг СМИ и запросов" language="ru">
      <Page size="A4" style={styles.page} layout={pageLayout}>
        <View style={styles.brand}>
          <View style={styles.row}>
            <Image style={styles.emblem} src={logoMark} />
            <View>
              <Text style={styles.brandName}>Мониторинг СМИ</Text>
              <Text style={[styles.small, styles.muted]}>и запросов жителей</Text>
            </View>
          </View>
          <Text style={styles.updated}>Данные обновлены{'\n'}{report.updated}</Text>
        </View>

        <View style={styles.titleBlock}>
          <Text style={styles.title}>{report.title}</Text>
          <Text style={styles.subtitle}>{report.days}. {report.category}</Text>
        </View>

        <View style={styles.stats}>
          {report.stats.map((stat) => (
            <View style={styles.stat} key={stat.label}>
              <View style={styles.statHead}>
                <Text style={[styles.small, styles.muted]}>{stat.label}</Text>
                <IconBox name={stat.icon} color={stat.color} colors={colors} style={styles.iconBox} />
              </View>
              <Text style={styles.statValue}>{stat.value}</Text>
              <Text style={[styles.small, styles.muted]}>{stat.hint}</Text>
            </View>
          ))}
        </View>

        <DigestBlock digest={report.digest} styles={styles} />

        <Text style={styles.section} minPresenceAhead={120}>Ключевые события</Text>
        {report.events.length === 0 && <Text style={styles.empty}>{report.emptyText}</Text>}
        {report.events.map((event) => <EventCard event={event} colors={colors} styles={styles} key={event.id} />)}

        {/* тенденции не разрываем между листами: их немного, и читаются они вместе */}
        {report.trends && (
          <View wrap={false}>
            <Text style={styles.section}>Тенденции недели</Text>
            {report.trends.length === 0 && <Text style={styles.empty}>В этой категории заметных тенденций за неделю нет.</Text>}
            {report.trends.map((trend) => (
              <View style={[styles.card, styles.trend]} key={trend.topic}>
                <IconBox name="trend" color="green" colors={colors} style={[styles.iconBox, styles.iconBoxLeft]} />
                <View style={styles.grow}>
                  <Text style={styles.trendTitle}>{trend.title}</Text>
                  <Text style={styles.summary}>{trend.text}</Text>
                  <Text style={styles.trendGrowth}>
                    {trend.now} сообщений за неделю, неделей ранее было {trend.before}
                  </Text>
                </View>
              </View>
            ))}
          </View>
        )}
      </Page>
    </Document>
  );
}

export function createReportBlob(report) {
  return pdf(<ReportDocument report={report} />).toBlob();
}
