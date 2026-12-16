package shop.dao;

import java.util.List;

public class OrderDao {
    private static final String FIND = "SELECT o.id, c.name FROM orders o JOIN customers c ON o.customer = c.id";

    public List<String> findAll() {
        return Db.query(FIND);
    }

    public List<String> items(String id) {
        return Db.query("SELECT item FROM order_items WHERE order_id = " + id);
    }

    public void update(String id, String status) {
        StringBuilder sql = new StringBuilder();
        sql.append("UPDATE orders ");
        sql.append("SET status = ? ");
        sql.append("WHERE id = ?");
        Db.exec(sql.toString(), status, id);
    }

    public void release(String item) {
        Db.exec("{call PKG_STOCK.RELEASE(?)}", item);
    }
}
