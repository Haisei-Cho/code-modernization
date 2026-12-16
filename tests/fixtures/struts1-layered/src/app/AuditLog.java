package app;

public class AuditLog {
    public static void write(Object q) {
        Jdbc.exec("INSERT INTO audit_log VALUES (?)", q);
    }
}
