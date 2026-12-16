package shop.dao;

import java.util.ArrayList;
import java.util.List;

/** The program's own JDBC helper (the driver is a library, so the map stops here). */
public final class Db {
    private Db() {
    }

    public static List<String> query(String sql, Object... args) {
        return new ArrayList<String>();
    }

    public static int count(String sql) {
        return query(sql).size();
    }

    public static void exec(String sql, Object... args) {
    }
}
