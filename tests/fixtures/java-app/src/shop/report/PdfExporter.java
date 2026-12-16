package shop.report;

import shop.dao.Db;

public class PdfExporter implements Exporter {
    public void export() {
        Db.query("SELECT * FROM sales_summary");
    }
}
