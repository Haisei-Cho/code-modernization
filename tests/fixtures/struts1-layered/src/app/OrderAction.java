package app;
public class OrderAction extends DispatchAction {
    private OrderService orderService = ServiceLocator.get("orderService");
    public ActionForward list(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        q.setAttribute("rows", orderService.findAll());
        return m.findForward("ok");
    }
    public ActionForward cancel(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        orderService.cancel(q.getParameter("id"));
        return m.findForward("edit");
    }
}
