package app;

import org.apache.struts.action.*;

public class LogonAction extends Action {
    public ActionForward execute(ActionMapping mapping, ActionForm form, javax.servlet.http.HttpServletRequest request,
                                 javax.servlet.http.HttpServletResponse response) throws Exception {
        return mapping.findForward("ok");
    }
}
