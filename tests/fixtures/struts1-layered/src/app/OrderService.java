package app;

import java.util.List;

public interface OrderService {
    List findAll();

    void cancel(String id);

    void save(String id);

    int total();
}
