package app;

public class ServiceLocator {
    public static OrderService get(String name) {
        return new OrderServiceImpl();
    }
}
