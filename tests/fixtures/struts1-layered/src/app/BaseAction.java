package app;
public abstract class BaseAction extends Action {
    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        AuditLog.write(q);
        return doExecute(m, f, q, r);
    }
    protected abstract ActionForward doExecute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r);
}
