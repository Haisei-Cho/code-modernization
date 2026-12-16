package shop.web;

import shop.report.CsvExporter;
import shop.report.Exporter;
import shop.report.Exporters;

public class ReportAction extends BaseAction {
    protected String doExecute(String type) {
        Exporter exporter = Exporters.of(type);
        exporter.export();
        Runnable later = new Runnable() {
            public void run() {
                new CsvExporter().export();
            }
        };
        later.run();
        try {
            Class.forName("shop.report.PdfExporter").newInstance();
        } catch (Exception e) {
            return "error";
        }
        return "ok";
    }
}
