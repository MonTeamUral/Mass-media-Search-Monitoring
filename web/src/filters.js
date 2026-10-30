// Подходит ли событие под выбранные темы, организации и отрасли.
// Если ничего не выбрано, подходят все события.
export function matchesTopics(event, topics) {
  if (!topics.length) return true;
  const text = `${event.title} ${event.summary} ${event.topics.join(' ')}`.toLowerCase();
  return topics.some((topic) => text.includes(topic.toLowerCase()));
}
