package app;

import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import org.apache.struts.action.Action;
import org.apache.struts.action.ActionForm;
import org.apache.struts.action.ActionForward;
import org.apache.struts.action.ActionMapping;

public abstract class BaseAction extends Action {
    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        AuditLog.write(q);
        return doExecute(m, f, q, r);
    }

    protected abstract ActionForward doExecute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r);
}
