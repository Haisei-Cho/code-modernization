package app;
public class UserAction extends Action {
    public ActionForward execute(ActionMapping m, ActionForm f, HttpServletRequest q, HttpServletResponse r) {
        return m.findForward("ok");
    }
}
