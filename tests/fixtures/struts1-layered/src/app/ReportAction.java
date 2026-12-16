package app;

import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import org.apache.struts.action.Action;
import org.apache.struts.action.ActionForm;
import org.apache.struts.action.ActionForward;
import org.apache.struts.action.ActionMapping;

public class ReportAction extends Action {
    private OrderService orderService;

    public void setOrderService(OrderService s) {
        orderService = s;
    }

    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        q.setAttribute("total", Integer.valueOf(orderService.total()));
        return m.findForward("ok");
    }
}
