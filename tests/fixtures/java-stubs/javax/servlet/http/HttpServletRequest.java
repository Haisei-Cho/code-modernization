package javax.servlet.http;

public interface HttpServletRequest {
    String getParameter(String name);

    void setAttribute(String name, Object value);
}
