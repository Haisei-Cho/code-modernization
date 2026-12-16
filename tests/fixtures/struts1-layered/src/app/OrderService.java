package app;
public interface OrderService { java.util.List findAll(); void cancel(String id); void save(String id); int total(); }
