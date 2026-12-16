package app;

import javax.servlet.http.HttpServletRequest;

public class LoginCheck {
    public static boolean ok(HttpServletRequest q) {
        return !Jdbc.query("SELECT id FROM sessions WHERE id = ?", q.getParameter("sid")).isEmpty();
    }
}
