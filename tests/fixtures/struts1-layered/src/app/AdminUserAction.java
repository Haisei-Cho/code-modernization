package app;
public class AdminUserAction extends Action {
    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        if (q.getParameter("top") != null) {
            return m.findForward("top");
        }
        return m.findForward("ok");
    }
}
