package app;

import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import org.apache.struts.action.Action;
import org.apache.struts.action.ActionForm;
import org.apache.struts.action.ActionForward;
import org.apache.struts.action.ActionMapping;

public class AdminUserAction extends Action {
    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        if (q.getParameter("top") != null) {
            return m.findForward("top");
        }
        return m.findForward("ok");
    }
}
