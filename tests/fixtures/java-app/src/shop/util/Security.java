package shop.util;

import java.util.List;
import shop.dao.Db;

public final class Security {
    private static final List<String> ROLES;

    static {
        ROLES = Db.query("SELECT name FROM roles");
    }

    private Security() {
    }

    public static void require(String role) {
        if (!ROLES.contains(role)) {
            throw new IllegalStateException(role);
        }
    }
}
