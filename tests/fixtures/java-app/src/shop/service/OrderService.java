package shop.service;

import java.util.List;

public interface OrderService {
    void cancel(String id);

    List<String> list();
}
