module.exports = async (args, params) => {
    const root = params.dir.root;
    const path = require("path");
    const appjson = path.join(root, "frontend", "app.json");
    console.log(JSON.stringify(require(appjson)));
};
