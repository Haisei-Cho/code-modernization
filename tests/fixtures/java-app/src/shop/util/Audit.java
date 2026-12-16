package shop.util;

import shop.dao.Db;

public final class Audit {
    private Audit() {
    }

    public static void write(String what) {
        Db.exec("INSERT INTO audit_log (what) VALUES (?)", what);
    }
}
