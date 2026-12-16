package app;
public class ReportAction extends Action {
    private OrderService orderService;
    public void setOrderService(OrderService s) { orderService = s; }
    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        q.setAttribute("total", orderService.total());
        return null;
    }
}
