package app;

import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import org.apache.struts.action.ActionForm;
import org.apache.struts.action.ActionForward;
import org.apache.struts.action.ActionMapping;
import org.apache.struts.actions.DispatchAction;

/** Every operation checks the login first; then DispatchAction calls the method the request names. */
public abstract class BaseDispatchAction extends DispatchAction {
    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        if (!LoginCheck.ok(q)) {
            return m.findForward("login");
        }
        return super.execute(m, f, q, r);
    }
}
