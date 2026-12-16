package app;

import java.util.List;

public class OrderServiceImpl implements OrderService {
    private OrderDao orderDao = new OrderDao();

    public List findAll() {
        return orderDao.select();
    }

    public void cancel(String id) {
        orderDao.update(id, "CANCELLED");
    }

    public void save(String id) {
        orderDao.update(id, "SAVED");
    }

    public int total() {
        return orderDao.select().size();
    }
}
