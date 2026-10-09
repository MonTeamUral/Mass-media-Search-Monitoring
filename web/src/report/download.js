// Сохраняет сводку на устройство в виде файла PDF.
// Библиотека для PDF большая, поэтому загружается только при первом скачивании.
export async function downloadReport(report) {
  const { createReportBlob } = await import('./ReportDocument.jsx');
  const url = URL.createObjectURL(await createReportBlob(report));
  const link = document.createElement('a');
  link.href = url;
  link.download = report.fileName;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
