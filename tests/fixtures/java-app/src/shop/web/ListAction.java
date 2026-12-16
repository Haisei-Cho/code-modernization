package shop.web;

import shop.service.OrderService;
import shop.service.OrderServiceImpl;

public class ListAction extends BaseAction {
    private final OrderService service = new OrderServiceImpl();

    protected String doExecute(String id) {
        return String.valueOf(service.list().size());
    }
}
