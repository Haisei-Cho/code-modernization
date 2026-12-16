package app;
public class OrderDao {
    public java.util.List select() { return Jdbc.query("SELECT * FROM orders"); }
    public void update(String id, String s) { Jdbc.exec("UPDATE orders SET status=? WHERE id=?", s, id); }
}
