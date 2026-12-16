package app;

import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import org.apache.struts.action.ActionForm;
import org.apache.struts.action.ActionForward;
import org.apache.struts.action.ActionMapping;

public class OrderAction extends BaseDispatchAction {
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
