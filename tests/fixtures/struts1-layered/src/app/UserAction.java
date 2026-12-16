package app;

import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import org.apache.struts.action.Action;
import org.apache.struts.action.ActionForm;
import org.apache.struts.action.ActionForward;
import org.apache.struts.action.ActionMapping;

public class UserAction extends Action {
    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        return m.findForward("ok");
    }
}
