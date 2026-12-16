package shop.service;

import java.util.ArrayList;
import java.util.List;
import shop.dao.OrderDao;
import shop.dao.Db;

public class OrderServiceImpl implements OrderService {
    private final OrderDao dao = new OrderDao();

    public void cancel(String id) {
        dao.update(id, "CANCELLED");
        List<String> items = dao.items(id);
        items.forEach(item -> dao.release(item));
    }

    public List<String> list() {
        List<String> out = new ArrayList<String>();
        dao.findAll().forEach(out::add);
        out.add(String.valueOf(new Line().total()));
        return out;
    }

    static class Line {
        int total() {
            return Db.count("SELECT COUNT(*) FROM order_lines");
        }
    }
}
