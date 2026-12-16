package shop.report;

import shop.dao.Db;

public class CsvExporter implements Exporter {
    public void export() {
        Db.query("SELECT * FROM sales");
    }
}
