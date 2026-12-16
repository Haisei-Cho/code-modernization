package shop.report;

public final class Exporters {
    private Exporters() {
    }

    public static Exporter of(String type) {
        return "pdf".equals(type) ? new PdfExporter() : new CsvExporter();
    }
}
