package app;

import java.util.List;

public class OrderDao {
    public List select() {
        return Jdbc.query("SELECT * FROM orders");
    }

    public void update(String id, String s) {
        Jdbc.exec("UPDATE orders SET status=? WHERE id=?", s, id);
    }
}
