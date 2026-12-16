package shop.web;

import shop.service.OrderService;
import shop.service.OrderServiceImpl;
import shop.util.Security;

public class OrderAction extends BaseAction {
    private final OrderService service = new OrderServiceImpl();

    protected String doExecute(String id) {
        service.cancel(id);
        return "ok";
    }

    protected void permission() {
        Security.require("admin");
    }
}
